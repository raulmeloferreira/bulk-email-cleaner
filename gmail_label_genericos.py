"""
Gmail - Marcador de E-mails Genéricos/Massivos (v4)
=====================================================
Detecta e-mails enviados em massa e aplica o label configurado.
Todas as configurações pessoais ficam no arquivo config.yaml.

COMO CONFIGURAR:
-----------------
1. Acesse https://console.cloud.google.com/
2. Crie/selecione um projeto > Ative a "Gmail API"
3. APIs & Services > OAuth consent screen > External > preencha nome e e-mail
4. Credentials > Create > OAuth client ID > Desktop app > Baixe o JSON
5. Salve o JSON como "credentials.json" na mesma pasta deste script
6. Instale dependências:
   pip install google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-client pyyaml

Na 1ª execução o browser abrirá para você autorizar o acesso.
"""

import os
import re
import json
import base64
import logging
import argparse
from datetime import datetime, timezone
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

try:
    import yaml
except ImportError:
    raise ImportError(
        "\n❌ Biblioteca 'pyyaml' não encontrada!\n"
        "Instale com: pip install pyyaml\n"
    )

# ============================================================
# CARREGA CONFIGURAÇÕES
# ============================================================

CONFIG_FILE = "config.yaml"

def carregar_config():
    if not os.path.exists(CONFIG_FILE):
        raise FileNotFoundError(
            f"\n❌ Arquivo '{CONFIG_FILE}' não encontrado!\n"
            "Ele deve estar na mesma pasta que este script.\n"
        )
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

cfg = carregar_config()

SCOPES              = ["https://www.googleapis.com/auth/gmail.modify"]
CREDENTIALS_FILE    = "credentials.json"
TOKEN_FILE          = "token.json"
ESTADO_FILE         = "estado.json"   # guarda o checkpoint entre execuções
LABEL_NAME          = cfg.get("label", "mensagem-generica")
MAX_EMAILS_POR_LOTE = cfg.get("max_emails_por_lote", 200)
APENAS_SIMULAR      = cfg.get("apenas_simular", True)
PASTA_ORIGEM        = cfg.get("pasta_origem", "INBOX")
MEU_EMAIL           = cfg.get("meu_email", "")
IDENTIFICADORES_PESSOAIS          = cfg.get("identificadores_pessoais", [])
DOMINIOS_TRANSACIONAIS_CONHECIDOS = cfg.get("dominios_transacionais", [])

PONTUACAO_MINIMA_MASSIVO = 4
PONTUACAO_MINIMA_INCERTO = 2


# ============================================================
# CHECKPOINT — estado entre execuções
# ============================================================

def carregar_estado() -> dict:
    """Lê o arquivo de estado salvo pela última execução."""
    if os.path.exists(ESTADO_FILE):
        try:
            with open(ESTADO_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def salvar_estado(estado: dict):
    """Grava o estado atual para ser usado na próxima execução."""
    try:
        with open(ESTADO_FILE, "w", encoding="utf-8") as f:
            json.dump(estado, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log.warning(f"⚠️  Não foi possível salvar estado: {e}")

def timestamp_para_data(ts_ms: int) -> str:
    """Converte timestamp em milissegundos para string legível."""
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

def timestamp_para_query_gmail(ts_ms: int) -> str:
    """Converte timestamp em milissegundos para formato de data da query Gmail (before:YYYY/MM/DD)."""
    dt = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y/%m/%d")

# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(f"gmail_scan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
    ]
)
log = logging.getLogger(__name__)


# ============================================================
# SINAIS DE E-MAIL MASSIVO
# ============================================================

CABECALHOS_MASSIVO = [
    "list-unsubscribe", "list-unsubscribe-post",
    "list-id", "list-post", "list-help", "list-subscribe",
    "x-mailchimp-id", "x-mc-user",
    "x-campaign", "x-campaign-id",
    "x-sg-eid", "x-sg-message-id",
    "x-mandrill-template",
    "x-brevo-campaign-id",
    "x-hubspot-msgid",
    "x-marketo-id",
    "x-salesforce-campaign",
    "x-klaviyo-campaign",
    "x-iterable-campaignid",
    "x-customer-io-campaign",
    "x-drip-campaign",
    "x-rdstation-campaign",      # RD Station (Brasil)
    "x-activecampaign-id",
]

REMETENTES_MARKETING = [
    "newsletter@", "news@", "noticias@", "boletim@",
    "marketing@", "promocoes@", "promo@", "ofertas@", "deals@",
    "hello@", "hi@", "contact@",
    "no-reply@", "noreply@", "donotreply@",  # peso menor
    "updates@", "update@", "notifications@",
    "campaigns@", "campaign@",
    "offers@", "sales@",
]

FEEDBACK_ID_MARKETING_STREAMS = [
    "broadcast", "bulk", "marketing", "newsletter",
    "campaign", "promo", "promotional",
]

# Linguagem de marketing no corpo (item 4 do checklist)
PADROES_LINGUAGEM_MARKETING = [
    r"confira noss[ao]s?\b", r"estamos felizes em anunciar",
    r"ofertas? (para|exclusiv)", r"nossa comunidade",
    r"noss[ao]s clientes", r"aproveite (essa|esta|a)",
    r"não perca\b", r"por tempo limitado",
    r"clique aqui para", r"saiba mais\b",
    r"acesse agora\b", r"garanta (o seu|a sua|já)",
    r"desconto exclusiv", r"frete grátis",
    r"última chance", r"oferta especial",
    r"você foi selecionado", r"parabéns, você",
    r"limited time offer", r"don't miss out",
    r"exclusive offer", r"shop now\b",
    r"unsubscribe\b", r"cancelar inscrição",
    r"manage (your )?preferences", r"email preferences",
    r"opt.?out\b", r"remove.?me\b",
    r"you('re| are) receiving this (email|because)",
    r"you received this (email|message) because",
]

# Estrutura HTML promocional (item 6 do checklist)
PADROES_HTML_MARKETING = [
    r'<a[^>]+href[^>]*>.*?(comprar|shop|buy|ver mais|see more|saiba mais).*?</a>',
    r'background-color\s*:\s*#[0-9a-f]{3,6}.*?padding',  # blocos coloridos com padding
    r'<!--\s*(header|footer|banner|hero)\s*-->',
    r'instagram\.com|facebook\.com|twitter\.com|linkedin\.com|youtube\.com',  # ícones de redes sociais
]


# ============================================================
# SINAIS DE E-MAIL PESSOAL / TRANSACIONAL
# ============================================================

# Assunto com termos transacionais (proteção forte)
ASSUNTO_TRANSACIONAL = [
    # Compras
    r"\bpedido\b", r"\border\b", r"\bcompra\b", r"\bpurchase\b",
    r"\bcomprovante\b", r"\breceipt\b", r"\binvoice\b",
    r"\bnota fiscal\b", r"\bnfe\b", r"\bdanfe\b",
    # Entrega
    r"\brastreamento\b", r"\btracking\b", r"\btracking information\b",
    r"\bentrega\b", r"\bdelivery\b", r"\bshipped\b", r"\bshipped to\b",
    r"\bdespacho\b", r"\benvio\b", r"\bpostado\b",
    # Segurança
    r"\bcódigo de verificação\b", r"\bverification code\b",
    r"\b2fa\b", r"\botp\b", r"\bsenha\b", r"\bpassword\b",
    r"\bredefinir\b", r"\breset\b", r"\bautenticação\b",
    r"\bconfirme seu\b", r"\bconfirm your\b",
    r"\bactivate\b", r"\bativar\b",
    # Financeiro
    r"\bextrato\b", r"\bsaldo\b", r"\btransferência\b", r"\bpix\b",
    r"\bboleto\b", r"\bcobrança\b", r"\bpagamento\b", r"\bpayment\b",
    r"\bvencimento\b", r"\bfatura\b",
    # Fiscal
    r"\binforme de rendimento\b", r"\binformes de rendimento\b",
    r"\binforme rendimento\b", r"\bdeclaração de imposto\b",
    r"\birpf\b", r"\bir 20\b", r"\bimposto de renda\b",
    r"\bdeclaração anual\b", r"\breceita federal\b",
    # Reservas
    r"\breserva\b", r"\bbooking\b", r"\bconfirmação\b", r"\bconfirmation\b",
    r"\bagendamento\b", r"\bappointment\b",
    # Conta
    r"\bsua conta\b", r"\byour account\b", r"\bcadastro aprovado\b",
    r"\bregistration\b", r"\bbem-vindo\b", r"\bwelcome\b",
    # Relatórios, denúncias e notificações de conteúdo (YouTube, redes sociais)
    r"\bvideo report\b", r"\bcontent report\b", r"\byour report\b",
    r"\bsua denúncia\b", r"\bseu report\b",
    r"\bcommunity guidelines\b", r"\bpolicy violation\b",
    r"\bthank you for (your |the )?report\b",
    r"\bwe received your\b", r"\brecebemos sua\b",
    r"\byour (video|content|channel)\b",
    r"\bappeal\b", r"\brecurso\b",
]

# Referências específicas no CORPO que indicam e-mail individual (item 8)
PADROES_CONTEXTO_INDIVIDUAL = [
    r"#\s*\d{5,}",                        # número de pedido/protocolo (#12345)
    r"\bpedido\s+n[°º.]?\s*\d+",          # Pedido nº 12345
    r"\bprotocolo\s+n[°º.]?\s*\d+",       # Protocolo nº 12345
    r"\bticket\s+#?\d+",                  # Ticket #12345
    r"\bcontrato\s+n[°º.]?\s*\d+",        # Contrato nº 12345
    r"\bfatura\s+n[°º.]?\s*\d+",          # Fatura nº 12345
    r"\bref[.:]?\s*[A-Z0-9\-]{6,}",       # Ref: ABC-123456
    r"\bcaso\s+n[°º.]?\s*\d+",            # Caso nº 12345
    r"em resposta (à sua|ao seu|a sua)",   # referência a conversa anterior
    r"conforme (combinado|solicitado|conversamos)",
    r"como (discutimos|acordamos|combinamos)",
    r"sua solicitação\b", r"your request\b",
    r"seu chamado\b", r"your ticket\b",
]

# Sinais de thread / conversa real (item 9)
CABECALHOS_THREAD = ["in-reply-to", "references"]

# Padrões de assinatura humana no corpo (item 10)
PADROES_ASSINATURA_HUMANA = [
    r"atenciosamente[,.]?\s*\n",
    r"abraços?[,.]?\s*\n",
    r"att[,.]?\s*\n",
    r"regards[,.]?\s*\n",
    r"best regards[,.]?\s*\n",
    r"thanks[,.]?\s*\n",
    r"\+\s*\d{2}[\s\-]?\d{4,5}[\s\-]?\d{4}",  # telefone
    r"cel[.:]?\s*\(?\d{2}\)?[\s\-]?\d{4,5}",  # celular
    r"fone[.:]?\s*\(?\d{2}\)?[\s\-]?\d{4}",   # fone
]


# ============================================================
# AUTENTICAÇÃO
# ============================================================

def autenticar():
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"\n❌ Arquivo '{CREDENTIALS_FILE}' não encontrado!\n"
                    "Siga as instruções no topo deste script.\n"
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as t:
            t.write(creds.to_json())
    return build("gmail", "v1", credentials=creds)


# ============================================================
# GERENCIAMENTO DE LABELS
# ============================================================

def obter_ou_criar_label(service, nome, cor_bg="#fad165", cor_texto="#000000"):
    labels = service.users().labels().list(userId="me").execute()
    for label in labels.get("labels", []):
        if label["name"].lower() == nome.lower():
            return label["id"]
    novo = service.users().labels().create(
        userId="me",
        body={
            "name": nome,
            "labelListVisibility": "labelShow",
            "messageListVisibility": "show",
            "color": {"backgroundColor": cor_bg, "textColor": cor_texto}
        }
    ).execute()
    log.info(f"🆕 Label '{nome}' criado")
    return novo["id"]


# ============================================================
# EXTRAÇÃO DE CORPO
# ============================================================

def extrair_corpo(payload: dict) -> tuple:
    """
    Retorna (texto_plano, html) extraídos recursivamente do payload.
    """
    texto, html = "", ""
    mime = payload.get("mimeType", "")
    data = payload.get("body", {}).get("data", "")

    if data:
        try:
            decoded = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
            if mime == "text/plain":
                texto = decoded
            elif mime == "text/html":
                html = decoded
        except Exception:
            pass

    for parte in payload.get("parts", []):
        t, h = extrair_corpo(parte)
        texto += t
        html  += h

    return texto, html


def html_para_texto(html: str) -> str:
    # Adiciona espaço antes de fechar tags para evitar palavras coladas
    texto = re.sub(r"</?(br|p|div|td|th|li|tr|h[1-6])[^>]*>", " ", html, flags=re.IGNORECASE)
    # Remove demais tags
    texto = re.sub(r"<[^>]+>", " ", texto)
    # Normaliza múltiplos espaços e separadores
    texto = re.sub(r"[\s\xa0\t]+", " ", texto)
    return texto.strip()


# ============================================================
# ANÁLISE DO CORPO (chamada apenas quando necessário)
# ============================================================

def analisar_corpo(service, msg_id: str) -> dict:
    """
    Baixa o corpo completo e retorna um dicionário com todos os
    sinais encontrados. Chamado apenas quando o e-mail já pontuou
    como potencialmente massivo nos cabeçalhos.
    """
    resultado = {
        "identificador_encontrado": None,
        "contexto_individual": None,
        "linguagem_marketing": None,
        "html_marketing": None,
        "assinatura_humana": None,
        "unsubscribe_no_corpo": False,
    }
    try:
        detalhes = service.users().messages().get(
            userId="me", id=msg_id, format="full"
        ).execute()
        texto_plano, html = extrair_corpo(detalhes.get("payload", {}))
        texto_html_limpo  = html_para_texto(html)
        # Normaliza espaços no texto plano também
        texto_plano       = re.sub(r"[\s\xa0\t]+", " ", texto_plano).strip()
        texto_completo    = texto_plano + " " + texto_html_limpo

        # 1. Identificadores pessoais (CPF, nome, empresa, newsletters)
        for termo in IDENTIFICADORES_PESSOAIS:
            # \b não funciona bem em e-mails com ; ou , — usa busca mais ampla para e-mails
            if "@" in termo:
                # Busca o e-mail ignorando separadores ao redor (;, ,, espaço)
                padrao = re.escape(termo)
            else:
                padrao = rf"\b{re.escape(termo)}\b"
            if re.search(padrao, texto_completo, re.IGNORECASE):
                resultado["identificador_encontrado"] = termo
                break

        # 2. Contexto individual real (pedido, protocolo, ticket)
        for padrao in PADROES_CONTEXTO_INDIVIDUAL:
            if re.search(padrao, texto_completo, re.IGNORECASE):
                resultado["contexto_individual"] = padrao
                break

        # 2b. Termos financeiros/transacionais no CORPO (boleto, vencimento, endereço)
        termos_financeiros_corpo = [
            r"\bboleto\b", r"\bvencimento\b", r"\bvencerá\b", r"\bvencer\b",
            r"\bemissão\b", r"\bvalor\b.*r\$", r"r\$\s*\d+",
            r"\bcep\b", r"\bendereço\b", r"\brua\b.*\d+", r"\bav\b.*\d+",
            r"\bseu endereço\b", r"\byour address\b",
        ]
        if not resultado["contexto_individual"]:
            for padrao in termos_financeiros_corpo:
                if re.search(padrao, texto_completo, re.IGNORECASE):
                    resultado["contexto_individual"] = f"financeiro/endereço no corpo: '{padrao}'"
                    break

        # 3. Linguagem de marketing / unsubscribe no corpo
        for padrao in PADROES_LINGUAGEM_MARKETING:
            if re.search(padrao, texto_completo, re.IGNORECASE):
                if "unsubscribe" in padrao or "cancelar inscrição" in padrao or "opt" in padrao:
                    resultado["unsubscribe_no_corpo"] = True
                else:
                    resultado["linguagem_marketing"] = padrao
                break

        # 4. Estrutura HTML promocional
        for padrao in PADROES_HTML_MARKETING:
            if re.search(padrao, html, re.IGNORECASE | re.DOTALL):
                resultado["html_marketing"] = padrao
                break

        # 5. Assinatura humana
        for padrao in PADROES_ASSINATURA_HUMANA:
            if re.search(padrao, texto_completo, re.IGNORECASE):
                resultado["assinatura_humana"] = padrao
                break

    except HttpError:
        pass

    return resultado


# ============================================================
# CLASSIFICAÇÃO PRINCIPAL
# ============================================================

def classificar_email(cabecalhos: list, service=None, msg_id: str = None) -> dict:
    """
    Sistema de pontuação em três etapas:
      1. Proteções imediatas (remetente próprio, identificador no assunto, thread)
      2. Pontuação de sinais massivos nos cabeçalhos
      3. Análise do corpo para confirmar ou reverter a classificação

    Retorna classificacao: "massivo" | "incerto" | "protegido" | "normal"
    """
    mapa = {h["name"].lower(): h["value"] for h in cabecalhos}

    assunto     = mapa.get("subject", "")
    assunto_low = assunto.lower()
    remetente   = mapa.get("from", "").lower()
    to          = mapa.get("to", "").lower()
    cc          = mapa.get("cc", "").lower()
    precedence  = mapa.get("precedence", "").lower()
    feedback_id = mapa.get("feedback-id", "").lower()

    # ----------------------------------------------------------
    # ETAPA 1 — PROTEÇÕES IMEDIATAS (sem análise de corpo)
    # ----------------------------------------------------------

    # Próprio remetente
    if MEU_EMAIL and MEU_EMAIL.lower() in remetente:
        return {"classificacao": "normal", "pontuacao": 0,
                "motivo": "E-mail enviado pelo próprio dono"}

    # Thread / resposta (item 9) — quase sempre pessoal
    if any(h in mapa for h in CABECALHOS_THREAD):
        return {"classificacao": "normal", "pontuacao": 0,
                "motivo": "Faz parte de uma thread (In-Reply-To / References)"}

    # Identificador pessoal no assunto
    for termo in IDENTIFICADORES_PESSOAIS:
        if re.search(rf"\b{re.escape(termo)}\b", assunto_low, re.IGNORECASE):
            return {"classificacao": "normal", "pontuacao": 0,
                    "motivo": f"Identificador '{termo}' no assunto"}

    # Assunto com termos transacionais fortes
    for padrao in ASSUNTO_TRANSACIONAL:
        if re.search(padrao, assunto_low, re.IGNORECASE):
            return {"classificacao": "protegido", "pontuacao": 0,
                    "motivo": f"Assunto transacional: '{padrao}'"}

    # ----------------------------------------------------------
    # ETAPA 2 — PONTUAÇÃO DE SINAIS MASSIVOS (cabeçalhos)
    # ----------------------------------------------------------

    sinais   = []
    pontuacao = 0

    # Cabeçalhos de lista/campanha (peso alto)
    for cab in CABECALHOS_MASSIVO:
        if cab in mapa:
            sinais.append(f"Cabeçalho de campanha: '{cab}'")
            pontuacao += 4
            break

    # Precedence
    if any(v in precedence for v in ["bulk", "list", "junk"]):
        sinais.append(f"Precedence: {precedence}")
        pontuacao += 3

    # Feedback-ID com padrão de marketing
    for stream in FEEDBACK_ID_MARKETING_STREAMS:
        if stream in feedback_id:
            sinais.append(f"Feedback-ID: '{stream}'")
            pontuacao += 3
            break

    # Remetente de marketing
    for rem in REMETENTES_MARKETING:
        if rem in remetente:
            peso = 1 if rem in ["no-reply@", "noreply@", "donotreply@"] else 2
            sinais.append(f"Remetente de marketing: '{rem}'")
            pontuacao += peso
            break

    # Múltiplos destinatários
    qtd = to.count(",") + cc.count(",")
    if qtd >= 4:
        sinais.append(f"Muitos destinatários ({qtd + 1}+)")
        pontuacao += 3
    elif qtd >= 1:
        sinais.append(f"Múltiplos destinatários ({qtd + 1})")
        pontuacao += 1

    # Destinatários ocultos
    if "undisclosed" in to or ("recipients" in to and "@" not in to):
        sinais.append("Destinatários ocultos")
        pontuacao += 3

    # Gmail IMPORTANT label ausente não é sinal aqui — verificado no loop principal

    # Pontuação insuficiente
    if pontuacao < PONTUACAO_MINIMA_INCERTO:
        return {"classificacao": "normal", "pontuacao": pontuacao,
                "motivo": f"Poucos sinais ({pontuacao} pts)"}

    # ----------------------------------------------------------
    # ETAPA 3 — ANÁLISE DO CORPO (só se pontuou nos cabeçalhos)
    # ----------------------------------------------------------

    corpo_info = {}
    if service and msg_id:
        corpo_info = analisar_corpo(service, msg_id)

    # Proteção: identificador pessoal no corpo
    if corpo_info.get("identificador_encontrado"):
        termo = corpo_info["identificador_encontrado"]
        primeiro_nome = IDENTIFICADORES_PESSOAIS[0] if IDENTIFICADORES_PESSOAIS else ""
        # Primeiro nome isolado com pontuação alta = pode ser personalização superficial
        # Qualquer outro identificador (e-mail, CPF, nome completo, newsletter) = sempre protege
        if termo == primeiro_nome and pontuacao >= PONTUACAO_MINIMA_MASSIVO:
            sinais.append(f"⚠️ Apenas primeiro nome '{termo}' encontrado (pode ser personalização superficial)")
        else:
            return {"classificacao": "protegido", "pontuacao": pontuacao,
                    "motivo": f"Identificador '{termo}' no corpo"}

    # Proteção: contexto individual real (pedido, protocolo, ticket)
    if corpo_info.get("contexto_individual"):
        return {"classificacao": "protegido", "pontuacao": pontuacao,
                "motivo": f"Contexto individual no corpo: '{corpo_info['contexto_individual']}'"}

    # Proteção: assinatura humana + pontuação baixa
    if corpo_info.get("assinatura_humana") and pontuacao < PONTUACAO_MINIMA_MASSIVO:
        return {"classificacao": "protegido", "pontuacao": pontuacao,
                "motivo": "Assinatura humana detectada"}

    # Proteção: domínio transacional sem cabeçalho de campanha
    tem_campanha = any(c in mapa for c in ["list-unsubscribe", "x-campaign", "x-campaign-id"])
    if not tem_campanha:
        for dominio in DOMINIOS_TRANSACIONAIS_CONHECIDOS:
            if dominio in remetente:
                return {"classificacao": "protegido", "pontuacao": pontuacao,
                        "motivo": f"Domínio transacional sem campanha: '{dominio}'"}

    # Reforço: linguagem de marketing ou unsubscribe no corpo aumentam pontuação
    # MAS apenas se não houver contexto financeiro/pessoal já detectado no corpo
    tem_contexto_pessoal = bool(
        corpo_info.get("identificador_encontrado") or
        corpo_info.get("contexto_individual") or
        corpo_info.get("assinatura_humana")
    )
    if not tem_contexto_pessoal:
        if corpo_info.get("linguagem_marketing"):
            sinais.append("Linguagem de marketing no corpo")
            pontuacao += 2
        if corpo_info.get("unsubscribe_no_corpo"):
            sinais.append("Link/texto de unsubscribe no corpo")
            pontuacao += 3
    if corpo_info.get("html_marketing") and not tem_contexto_pessoal:
        sinais.append("Estrutura HTML promocional")
        pontuacao += 1

    # Zona de incerteza (item 12)
    if pontuacao < PONTUACAO_MINIMA_MASSIVO:
        return {"classificacao": "incerto", "pontuacao": pontuacao,
                "motivo": " | ".join(sinais)}

    return {"classificacao": "massivo", "pontuacao": pontuacao,
            "motivo": " | ".join(sinais)}


# ============================================================
# PROCESSAMENTO
# ============================================================

def processar_emails(service, label_id_massivo, label_id_incerto, estado: dict, forcar_delete: bool = False):
    """
    Processa e-mails em ordem retrocrônica (mais recente → mais antigo).
    Usa estado.json para retomar de onde parou na última execução.
    """
    chave_estado = f"{PASTA_ORIGEM or 'ALL'}"
    checkpoint   = estado.get(chave_estado)  # timestamp ms do e-mail mais antigo já visto

    # Monta query base
    query = f"-label:{LABEL_NAME} -label:{LABEL_NAME}-incerto"
    if PASTA_ORIGEM == "INBOX":
        query = f"in:inbox {query}"
    elif PASTA_ORIGEM == "SPAM":
        query = f"in:spam {query}"

    # Se existe checkpoint, busca apenas e-mails ANTERIORES ao ponto já processado
    if checkpoint:
        data_before = timestamp_para_query_gmail(checkpoint)
        query += f" before:{data_before}"
        log.info(f"🔖 Retomando do checkpoint: processando e-mails anteriores a {timestamp_para_data(checkpoint)}")
    else:
        log.info("🆕 Primeira execução — processando do mais recente para o mais antigo")

    log.info(f"🔍 Query: '{query}'")
    log.info(f"{'⚠️  SIMULAÇÃO' if APENAS_SIMULAR else '🏷️  MODO REAL'}")
    log.info("-" * 75)

    total_analisados  = 0
    total_massivos    = 0
    total_incertos    = 0
    total_protegidos  = 0
    total_bytes       = 0
    processados       = 0
    page_token        = None
    timestamp_mais_antigo = checkpoint
    remetentes_massivos   = {}  # { "email@dominio.com": contagem }

    while processados < MAX_EMAILS_POR_LOTE:
        lote   = min(500, MAX_EMAILS_POR_LOTE - processados)
        params = {"userId": "me", "q": query + " larger:0", "maxResults": lote}
        if page_token:
            params["pageToken"] = page_token

        resultado  = service.users().messages().list(**params).execute()
        mensagens  = resultado.get("messages", [])

        if not mensagens:
            log.info("✅ Sem mais mensagens.")
            break

        # Buscar tamanhos e ordenar do maior para o menor
        log.info(f"📦 Lote: {len(mensagens)} — ordenando por tamanho...")
        msgs_size = []
        for msg in mensagens:
            try:
                meta = service.users().messages().get(
                    userId="me", id=msg["id"], format="minimal"
                ).execute()
                msgs_size.append({
                    "id":   msg["id"],
                    "size": meta.get("sizeEstimate", 0),
                    "labels": meta.get("labelIds", []),
                })
            except HttpError:
                msgs_size.append({"id": msg["id"], "size": 0, "labels": []})

        msgs_size.sort(key=lambda x: x["size"], reverse=True)
        if msgs_size:
            log.info(f"   Maior: {msgs_size[0]['size']/1024:.1f} KB | "
                     f"Menor: {msgs_size[-1]['size']/1024:.1f} KB")
        log.info("-" * 75)

        for msg in msgs_size:
            try:
                kb = msg["size"] / 1024
                eh_importante = "IMPORTANT" in msg.get("labels", [])

                detalhes = service.users().messages().get(
                    userId="me", id=msg["id"], format="metadata",
                    metadataHeaders=[
                        "From", "To", "CC", "Subject", "Precedence",
                        "Feedback-ID", "X-Mailer", "Auto-Submitted",
                        "In-Reply-To", "References",
                        "List-Unsubscribe", "List-Unsubscribe-Post",
                        "List-Id", "List-Post", "List-Help", "List-Subscribe",
                        "X-MailChimp-ID", "X-MC-User",
                        "X-Campaign", "X-Campaign-ID",
                        "X-SG-EID", "X-SG-Message-ID",
                        "X-Mandrill-Template", "X-Brevo-Campaign-ID",
                        "X-HubSpot-MsgID", "X-Marketo-ID",
                        "X-Klaviyo-Campaign", "X-Iterable-CampaignId",
                        "X-Customer-IO-Campaign", "X-Drip-Campaign",
                        "X-Salesforce-Campaign", "X-RDStation-Campaign",
                        "X-ActiveCampaign-ID",
                    ]
                ).execute()

                cabecalhos = detalhes.get("payload", {}).get("headers", [])

                # Captura o timestamp do e-mail para o checkpoint
                ts_email = detalhes.get("internalDate")  # string com ms desde epoch
                if ts_email:
                    ts_int = int(ts_email)
                    if timestamp_mais_antigo is None or ts_int < timestamp_mais_antigo:
                        timestamp_mais_antigo = ts_int
                if eh_importante:
                    total_protegidos += 1
                    assunto   = next((h["value"] for h in cabecalhos if h["name"].lower() == "subject"), "?")
                    remetente = next((h["value"] for h in cabecalhos if h["name"].lower() == "from"), "?")
                    log.info(f"🛡️  IMPORTANTE| {kb:6.1f} KB | De: {remetente[:35]:<35} | {assunto[:40]}")
                    total_analisados += 1
                    processados      += 1
                    continue

                analise = classificar_email(cabecalhos, service, msg["id"])
                total_analisados += 1
                processados      += 1

                assunto   = next((h["value"] for h in cabecalhos if h["name"].lower() == "subject"), "(sem assunto)")
                remetente = next((h["value"] for h in cabecalhos if h["name"].lower() == "from"), "?")

                if analise["classificacao"] == "massivo":
                    total_massivos += 1
                    total_bytes    += msg["size"]
                    acao = "🗑️→LIXEIRA" if forcar_delete else "🗑️  MASSIVO"
                    log.info(f"{acao}  | {kb:6.1f} KB | De: {remetente[:35]:<35} | "
                             f"{assunto[:40]:<40} | {analise['motivo']}")

                    # Rastreia remetente para o ranking
                    email_rem = re.search(r"<([^>]+)>", remetente)
                    chave_rem = email_rem.group(1).lower() if email_rem else remetente.strip().lower()
                    remetentes_massivos[chave_rem] = remetentes_massivos.get(chave_rem, 0) + 1
                    if not APENAS_SIMULAR:
                        if forcar_delete:
                            service.users().messages().trash(
                                userId="me", id=msg["id"]
                            ).execute()
                        else:
                            service.users().messages().modify(
                                userId="me", id=msg["id"],
                                body={"addLabelIds": [label_id_massivo]}
                            ).execute()

                elif analise["classificacao"] == "incerto":
                    total_incertos += 1
                    log.info(f"❓  INCERTO   | {kb:6.1f} KB | De: {remetente[:35]:<35} | "
                             f"{assunto[:40]:<40} | {analise['motivo']}")
                    if not APENAS_SIMULAR:
                        service.users().messages().modify(
                            userId="me", id=msg["id"],
                            body={"addLabelIds": [label_id_incerto]}
                        ).execute()

                elif analise["classificacao"] == "protegido":
                    total_protegidos += 1
                    log.info(f"🛡️  PROTEGIDO | {kb:6.1f} KB | De: {remetente[:35]:<35} | "
                             f"{assunto[:40]:<40} | {analise['motivo']}")

            except HttpError as e:
                log.warning(f"⚠️  Erro na mensagem {msg['id']}: {e}")

        # Salva checkpoint após cada lote (mesmo em simulação, para não reprocessar)
        if timestamp_mais_antigo:
            estado[chave_estado] = timestamp_mais_antigo
            salvar_estado(estado)
            log.info(f"🔖 Checkpoint salvo: próxima execução retoma antes de {timestamp_para_data(timestamp_mais_antigo)}")

        # Estatísticas do lote
        total_lote = total_massivos + total_incertos + total_protegidos + (total_analisados - total_massivos - total_incertos - total_protegidos)
        if total_analisados > 0:
            def pct(n): return f"{n/total_analisados*100:.1f}%"
            normais = total_analisados - total_massivos - total_incertos - total_protegidos
            mb_lote = total_bytes / (1024 * 1024)
            log.info("─" * 75)
            log.info(f"📊 LOTE ACUMULADO até agora:")
            log.info(f"   Total analisados : {total_analisados}")
            log.info(f"   🗑️  Massivos       : {total_massivos:>6}  ({pct(total_massivos):>6})")
            log.info(f"   ❓  Incertos       : {total_incertos:>6}  ({pct(total_incertos):>6})")
            log.info(f"   🛡️  Protegidos     : {total_protegidos:>6}  ({pct(total_protegidos):>6})")
            log.info(f"   ✅  Normais        : {normais:>6}  ({pct(normais):>6})")
            log.info(f"   💾  Espaço marcado : ~{mb_lote:.1f} MB")

            # Top remetentes massivos
            if remetentes_massivos:
                top = sorted(remetentes_massivos.items(), key=lambda x: x[1], reverse=True)[:10]
                log.info(f"   📬 Top remetentes massivos (use 'from:' no Gmail para limpar):")
                for i, (rem, qtd) in enumerate(top, 1):
                    log.info(f"      {i:>2}. {qtd:>4}x  from:{rem}")
            log.info("─" * 75)

        page_token = resultado.get("nextPageToken")
        if not page_token:
            log.info("✅ Todos os e-mails desta janela foram processados.")
            break

    return total_analisados, total_massivos, total_incertos, total_protegidos, total_bytes


# ============================================================
# MAIN
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description="Gmail - Marcador de E-mails Genéricos/Massivos"
    )
    parser.add_argument(
        "-f", "--force-delete",
        action="store_true",
        help="Move e-mails massivos diretamente para a lixeira (trash) em vez de apenas labelar"
    )
    args = parser.parse_args()
    forcar_delete = args.force_delete

    log.info("=" * 75)
    log.info("  Gmail - Marcador de E-mails Genéricos/Massivos  (v6)")
    log.info("=" * 75)
    if forcar_delete:
        log.info("🗑️  MODO LIXEIRA ATIVO — e-mails massivos serão movidos para o trash")
        log.info("   (ficam na lixeira por 30 dias antes de sumir definitivamente)")
        log.info("   Acompanhe em tempo real abrindo a Lixeira no Gmail\n")

    try:
        log.info("🔐 Autenticando...")
        service = autenticar()
        log.info("✅ Autenticado!\n")

        estado = carregar_estado()
        chave  = f"{PASTA_ORIGEM or 'ALL'}"
        if chave in estado:
            log.info(f"📂 Estado anterior: última análise chegou até {timestamp_para_data(estado[chave])}")
        else:
            log.info("📂 Nenhum estado anterior — começando do e-mail mais recente")

        label_id_massivo = obter_ou_criar_label(service, LABEL_NAME,
                                                 cor_bg="#fad165", cor_texto="#000000")
        label_id_incerto = obter_ou_criar_label(service, f"{LABEL_NAME}-incerto",
                                                 cor_bg="#ff7537", cor_texto="#ffffff")
        if not forcar_delete:
            log.info(f"   Label massivo : '{LABEL_NAME}'")
            log.info(f"   Label incerto : '{LABEL_NAME}-incerto' (revisar manualmente)\n")

        total, massivos, incertos, protegidos, bytes_total = processar_emails(
            service, label_id_massivo, label_id_incerto, estado, forcar_delete
        )

        mb = bytes_total / (1024 * 1024)
        log.info("\n" + "=" * 75)
        log.info("📊 RESUMO FINAL")
        log.info(f"   Total analisados : {total}")
        log.info(f"   🗑️  Massivos       : {massivos} {'→ movidos para lixeira' if forcar_delete and not APENAS_SIMULAR else ''}")
        log.info(f"   ❓  Incertos       : {incertos}  ← revisar label '{LABEL_NAME}-incerto'")
        log.info(f"   🛡️  Protegidos     : {protegidos}")
        log.info(f"   ✅  Normais        : {total - massivos - incertos - protegidos}")
        if massivos:
            log.info(f"   💾  Espaço a liberar: ~{mb:.1f} MB")
        log.info(f"   Modo : {'SIMULAÇÃO (nada alterado)' if APENAS_SIMULAR else ('LIXEIRA' if forcar_delete else 'REAL (label)')}")
        if not APENAS_SIMULAR and not forcar_delete:
            log.info(f"\n   👉 Gmail: label '{LABEL_NAME}' → revisar e apagar")
        if incertos:
            log.info(f"   👉 Gmail: label '{LABEL_NAME}-incerto' → revisar com cuidado")
        log.info("=" * 75)

    except FileNotFoundError as e:
        log.error(str(e))
    except HttpError as e:
        log.error(f"Erro Gmail API: {e}")
    except KeyboardInterrupt:
        log.info("\n⛔ Interrompido.")


if __name__ == "__main__":
    main()
