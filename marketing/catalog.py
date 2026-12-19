"""Shared with the read-only agent. Keep the three copies identical."""

import math
import re


def count(value):
    # NRQL sums and Search Console counts can be JSON floats. Never round cents.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not re.fullmatch(r"[0-9]{1,15}", str(value)):
        raise ValueError("invalid count")
    return int(value)


def metric(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid metric")
    return value


def label(value, allowed):
    return value if value in allowed else "unclassified"


EVENTS = set(
    """page_view session_start first_visit user_engagement signature_view signature_start
signature_otp_requested signature_email_verified signature_application_open signature_documents_ready signature_checkout
correction_open correction_submit status_open status_view payment_confirmation_view whatsapp_click
register_click calculator_open calculator_use comparison_open feature_open signature_guide
contact_submit_click woo_activate woo_download tutorial_click faq_open pricing_view plan_select
scroll_depth""".split()
)
CHANNELS = set("google meta instagram bing ai direct referral other unknown".split())
CAMPAIGNS = set("firma_panama registro_panama folios_panama none unknown other".split())
SLOTS = set("hero pricing footer floating requirements guide body navigation".split())
TERMS = set(
    """venta go ventago tecodigi panama panamá firma firmas electronica electrónica digitales
digital dgi de para en la mi del certificado como cómo sacar obtener precio solicitud facturacion
facturación facturas factura facturador gratis gratuito punto venta pac empresas renovar
renovación y sistema online comercio electronico electrónico""".split()
)
# Keep aligned with the public routes in Landing js/marketing.js.
PAGES = {
    "/",
    "/calculadora-facturacion-electronica/",
    "/cambiar-facturador-gratuito-dgi-a-pac/",
    "/clientes/",
    "/como-funciona/",
    "/contacto/",
    "/cotizaciones/",
    "/factura-ia/",
    "/facturacion-electronica-en-panama/",
    "/facturacion-electronica-para-pequenas-empresas/",
    "/facturacion/",
    "/facturador-gratuito-dgi-vs-pac/",
    "/firma-digital-en-panama/",
    "/firma-electronica/",
    "/impresion-documentos/",
    "/impresora-bluetooth/",
    "/legal/privacidad/",
    "/legal/terminos/",
    "/mejor-sistema-facturacion-electronica-panama/",
    "/planes/",
    "/plataformas/",
    "/preguntas-frecuentes/",
    "/productos-servicios/",
    "/register/",
    "/reportes/",
    "/woocommerce/",
}

GA = {
    "overview": {},
    "pages": {"pagePath": PAGES},
    "traffic": {"deviceCategory": {"desktop", "mobile", "tablet", "smart tv"}},
    "events": {"eventName": EVENTS},
    "campaigns": {
        "eventName": EVENTS,
        "customEvent:vg_channel": CHANNELS,
        "customEvent:vg_campaign": CAMPAIGNS,
    },
    "placements": {"eventName": EVENTS, "customEvent:vg_placement": SLOTS},
}

CONVERSIONS = set(
    "created checkout paid submitted issued refunded correction_requested corrected".split()
)
REPORTS = {
    **dict.fromkeys(GA, "GA4"),
    "seo": "Search Console",
    "keywords": "Search Console",
    "conversions": "VentaGO",
}
