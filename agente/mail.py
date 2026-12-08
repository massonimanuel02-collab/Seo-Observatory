"""Arma el mail semanal (números de SQL, interpretación de la IA) y lo manda con la API de Resend.

El HTML es un tablero: tarjetas con los totales, una tabla por tipo de hallazgo y una tarjeta por
recomendación. Estilos en línea y tablas para ubicar las cosas: es lo que respetan Gmail y Outlook.
"""
import html
import json
import os
import urllib.request
from datetime import date

from agente.config import REMITENTE, UMBRAL_CLICS
from agente.detectar import num

JEV = {"agente": "🤖", "hibrido": "🤝", "persona": "👤"}
QUIEN = {"agente": "lo hace el agente", "hibrido": "el agente lo prepara y vos lo aprobás", "persona": "lo hacés vos"}
LEYENDA = " · ".join(f"{JEV[k]} {QUIEN[k]}" for k in JEV)
SIN_IA = "La IA no respondió esta semana: van los números solos."

VERDE, ROJO, GRIS, BORDE, LINEA = "#1a7f37", "#cf222e", "#656d76", "#d0d7de", "#eaeef2"
AMARILLO = ("#fff8c5", "#d4a72c")  # (fondo, borde) de los avisos
COLOR_JEV = {"agente": "#0969da", "hibrido": "#8250df", "persona": "#9a6700"}
# (título, clave en totales, decimales, unidad, unidad de la diferencia, si bajar es mejorar).
# Las unidades van con espacio duro ( ) para que el "%" no quede solo en otra línea.
KPIS = [("Clics", "clics", 0, "", "", False), ("Impresiones", "impresiones", 0, "", "", False),
        ("CTR", "ctr", 1, " %", " pp", False), ("Posición media", "posicion", 1, "", "", True)]


def armar(datos, respuesta):
    """Devuelve (asunto, texto, html). respuesta es lo que devolvió el estratega, o None."""
    if datos["fin"]:
        desde, fin = date.fromisoformat(datos["desde"]), date.fromisoformat(datos["fin"])
        asunto = f"Observatorio SEO · Semana {desde:%d/%m} – {fin:%d/%m}"
    else:
        asunto = "Observatorio SEO · Sin datos"

    hallazgos = {h["id"]: h for h in datos["hallazgos"]}
    secciones = []  # (título, [líneas])
    if datos["aviso"]:
        secciones.append(("Aviso", [datos["aviso"]]))
    if hallazgos:
        secciones.append(("Los números", [hallazgos[1]["texto"]]))
    if respuesta:
        secciones.append(("Qué pasó", [respuesta["diagnostico"]]))
    if len(hallazgos) > 1:
        secciones.append(("Los datos de la semana", [h["texto"] for h in datos["hallazgos"][1:]]))
    if respuesta and respuesta["recomendaciones"]:
        secciones.append(("Qué haría", [
            f"{JEV[r['jev']]} {r['accion']}\n{r['motivo']}\nDato: {hallazgos[r['hallazgo_id']]['texto']}"
            for r in respuesta["recomendaciones"]
        ] + [LEYENDA]))
    if respuesta and respuesta["advertencias"]:
        secciones.append(("Ojo", respuesta["advertencias"]))
    if datos["completa"] and not respuesta:
        secciones.append(("Sin análisis", [SIN_IA]))

    texto = "\n\n".join(
        f"{titulo}\n" + "\n".join("- " + linea.replace("\n", "\n  ") for linea in lineas)  # sangría en las líneas de continuación
        for titulo, lineas in secciones
    )
    return asunto, texto, tablero(asunto, datos, respuesta, hallazgos)


def t(texto):
    """Escapa todo: las consultas las escribe cualquiera en Google y el diagnóstico lo escribe la IA."""
    return html.escape(str(texto)).replace("\n", "<br>")


def gris(texto):
    return f'<span style="color:{GRIS};font-size:12px">{texto}</span>'


def caja(contenido, fondo, borde):
    return (f'<div style="background:{fondo};border-left:4px solid {borde};border-radius:6px;'
            f'padding:10px 14px;margin:8px 0">{contenido}</div>')


def seccion(titulo, contenido):
    return f'<h2 style="font-size:16px;margin:24px 0 8px">{t(titulo)}</h2>{contenido}'


def tarjetas(totales, comparar):
    """4 tarjetas como st.metric en el dashboard. Con ventana incompleta, sin comparación.

    inline-block de ancho fijo: entran 4 por fila en 600 px y bajan a 2 por fila en un celular
    (los clientes de mail no respetan media queries de forma pareja).
    """
    celdas = ""
    for titulo, clave, decimales, unidad, unidad_dif, bajar_es_mejor in KPIS:
        ahora, detalle, color = totales["actual"][clave] or 0, "&nbsp;", GRIS
        if comparar:
            antes = totales["anterior"][clave] or 0
            if ahora == antes:
                detalle = "= sin cambios"
            else:
                color = VERDE if (ahora > antes) != bajar_es_mejor else ROJO
                detalle = (f"{'▲' if ahora > antes else '▼'} {num(abs(ahora - antes), decimales)}{unidad_dif}"
                           f" · antes {num(antes, decimales)}{unidad}")
        celdas += (
            f'<div style="display:inline-block;vertical-align:top;width:114px;margin:4px;padding:10px 12px;'
            f'border:1px solid {BORDE};border-radius:8px">'
            f'<div style="font-size:11px;color:{GRIS};text-transform:uppercase;letter-spacing:.04em">{titulo}</div>'
            f'<div style="font-size:24px;font-weight:700;margin:2px 0">{num(ahora, decimales)}{unidad}</div>'
            f'<div style="font-size:12px;color:{color}">{detalle}</div></div>'
        )
    return f'<div style="margin:0 -4px">{celdas}</div>'


def tabla(titulo, nota, encabezados, filas):
    """Primera columna a la izquierda (texto), el resto a la derecha (números). Las celdas ya vienen escapadas."""
    th = "".join(f'<th style="padding:6px 8px;border-bottom:1px solid {BORDE};font-size:11px;color:{GRIS};'
                 f'text-transform:uppercase;font-weight:600;text-align:{"right" if i else "left"}">{h}</th>'
                 for i, h in enumerate(encabezados))
    tr = "".join("<tr>" + "".join(f'<td style="padding:7px 8px;border-bottom:1px solid {LINEA};vertical-align:top;'
                                  f'text-align:{"right" if i else "left"}{"" if i else ";word-break:break-word"}">{c}</td>'
                                  for i, c in enumerate(fila)) + "</tr>"
                 for fila in filas)
    return (f'<h3 style="font-size:14px;margin:18px 0 2px">{t(titulo)}</h3><div style="margin-bottom:6px">{gris(t(nota))}</div>'
            f'<table width="100%" cellpadding="0" cellspacing="0" style="font-size:13px;border-collapse:collapse">'
            f'<tr>{th}</tr>{tr}</table>')


def barra(n, maximo, color):
    return (f'<div style="height:5px;width:{round(100 * n / maximo)}%;background:{color};'
            f'border-radius:3px;margin-top:3px;font-size:0;line-height:0">&nbsp;</div>')


def con_antes(ahora, antes):
    return f"{num(ahora)} {gris(f'(antes {num(antes)})')}"


def datos_semana(hallazgos):
    """Una tabla por tipo de hallazgo, con las mismas filas que 'Los datos de la semana' en el texto."""
    tipos = {}
    for h in hallazgos[1:]:
        tipos.setdefault(h["tipo"].split("_")[0], []).append(h)
    partes = []

    if "pagina" in tipos:
        maximo = max(max(p["clics_antes"], p["clics_ahora"]) for p in tipos["pagina"])
        filas = []
        for p in tipos["pagina"]:
            color = VERDE if p["diferencia"] > 0 else ROJO
            filas.append([t(p["pagina"]) + barra(p["clics_antes"], maximo, BORDE) + barra(p["clics_ahora"], maximo, color),
                          p["clics_antes"], p["clics_ahora"],
                          f'<b style="color:{color}">{p["diferencia"]:+d}</b>'])
        partes.append(tabla("Páginas que suben y que bajan",
                            f"Clics de esta semana contra la anterior; solo cambios de {UMBRAL_CLICS} o más. "
                            "Barra gris: antes · de color: ahora.",
                            ["Página", "Antes", "Ahora", "Dif."], filas))
    if "oportunidad" in tipos:
        partes.append(tabla("Muchas impresiones, casi sin clics",
                            "Últimos 28 días · solo consultas visibles (sin las anónimas)",
                            ["Consulta → página", "Impr.", "Clics", "Posición"],
                            [[f'"{t(o["consulta"])}"<br>' + gris("→ " + t(o["pagina"])),
                              num(o["impresiones"]), o["clics"], num(o["posicion"], 1)] for o in tipos["oportunidad"]]))
    if "consulta" in tipos:
        partes.append(tabla("Consultas nuevas", "Aparecen por primera vez esta semana · solo consultas visibles",
                            ["Consulta", "Impr.", "Clics"],
                            [[f'"{t(c["consulta"])}"', num(c["impresiones"]), c["clics"]] for c in tipos["consulta"]]))
    for m in tipos.get("marca", []):
        partes.append(tabla("Marca y sin marca", "Esta semana contra la anterior · solo consultas visibles",
                            ["", "Clics", "Impresiones"],
                            [[t(g["tipo"].capitalize()), con_antes(g["clics_ahora"], g["clics_antes"]),
                              con_antes(g["impresiones_ahora"], g["impresiones_antes"])] for g in m["grupos"]]))
    return "".join(partes)


def recomendacion(r, dato):
    color = COLOR_JEV[r["jev"]]
    return (f'<div style="border:1px solid {BORDE};border-left:4px solid {color};border-radius:6px;padding:10px 14px;margin:10px 0">'
            f'<div style="font-size:12px;font-weight:600;color:{color}">{JEV[r["jev"]]} {QUIEN[r["jev"]].capitalize()}</div>'
            f'<div style="font-weight:600;margin:4px 0">{t(r["accion"])}</div>'
            f'<div>{t(r["motivo"])}</div>'
            f'<div style="margin-top:6px">{gris("Dato: " + t(dato))}</div></div>')


def tablero(asunto, datos, respuesta, hallazgos):
    titulo, _, semana = asunto.partition(" · ")
    partes = []
    if datos["aviso"]:
        partes.append(caja(t(datos["aviso"]), *AMARILLO))
    if hallazgos:
        partes.append(seccion("Los números", tarjetas(hallazgos[1], datos["completa"])))
    if respuesta:
        partes.append(seccion("Qué pasó", caja(t(respuesta["diagnostico"]), "#f6f8fa", "#0969da")))
    if len(hallazgos) > 1:
        partes.append(seccion("Los datos de la semana", datos_semana(datos["hallazgos"])))
    if respuesta and respuesta["recomendaciones"]:
        partes.append(seccion("Qué haría", "".join(
            recomendacion(r, hallazgos[r["hallazgo_id"]]["texto"]) for r in respuesta["recomendaciones"])))
    if respuesta and respuesta["advertencias"]:
        partes.append(seccion("Ojo", caja('<ul style="margin:0;padding-left:18px">'
                                          + "".join(f"<li>{t(a)}</li>" for a in respuesta["advertencias"])
                                          + "</ul>", *AMARILLO)))
    if datos["completa"] and not respuesta:
        partes.append(seccion("Sin análisis", caja(t(SIN_IA), "#f6f8fa", BORDE)))

    return (
        '<div style="background:#f6f8fa;padding:16px 8px;font-family:-apple-system,\'Segoe UI\',Roboto,Helvetica,Arial,'
        'sans-serif;font-size:14px;line-height:1.5;color:#1f2328">'
        f'<div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid {BORDE};border-radius:8px">'
        '<div style="background:#0d1117;color:#ffffff;padding:16px 20px;border-radius:8px 8px 0 0">'
        f'<div style="font-size:20px;font-weight:700">📈 {t(titulo)}</div>'
        f'<div style="font-size:13px;color:#9198a1">{t(semana)}</div></div>'
        f'<div style="padding:0 20px 20px">{"".join(partes)}</div>'
        f'<div style="padding:12px 20px;border-top:1px solid {BORDE};font-size:12px;color:{GRIS}">'
        'Datos de la API de Search Console. Los números salen de SQL; el texto lo escribe la IA.</div>'
        '</div></div>'
    )


def enviar(asunto, texto, cuerpo_html, clave_idempotencia):
    """Manda el mail. Si Resend responde con error, urlopen lanza HTTPError y el job falla.

    La clave de idempotencia hace que Resend no lo mande dos veces si se reintenta en 24 horas.
    """
    pedido = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps({
            "from": REMITENTE,
            "to": [os.environ["MAIL_DESTINO"]],
            "subject": asunto,
            "text": texto,
            "html": cuerpo_html,
        }).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['RESEND_API_KEY']}",
            "Content-Type": "application/json",
            "Idempotency-Key": clave_idempotencia,
            "User-Agent": "observatorio-seo",
        },
    )
    urllib.request.urlopen(pedido, timeout=30).close()
