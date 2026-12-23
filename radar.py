#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Radar de Granizo EUA.

Gera uma pagina estatica (docs/index.html + docs/dados.js) com mapa, rankings
de granizo e clima, e envia uma notificacao diaria pelo ntfy.sh.
So usa a biblioteca padrao do Python.

Uso:
  python radar.py              gera a pagina e envia a notificacao do dia
  python radar.py --gerar      so gera a pagina (guarda a notificacao para depois)
  python radar.py --notificar  envia a notificacao guardada pelo --gerar
  python radar.py --teste      envia um apito de teste (prioridade 5)
  python radar.py --aviso-falha  avisa que a execucao falhou
"""
import csv
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_DOCS = os.path.join(PASTA, "docs")
ARQ_HTML = os.path.join(PASTA_DOCS, "index.html")
ARQ_DADOS = os.path.join(PASTA_DOCS, "dados.js")
ARQ_NOTIF = os.path.join(PASTA, "saida", "notificacao.json")
PREFIXO_JS = "window.DADOS="

URL_LSR = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/lsr.py"
URL_SPC = "https://www.spc.noaa.gov/products/outlook/day1otlk_hail.nolyr.geojson"
URL_NWS_POINTS = "https://api.weather.gov/points/{lat},{lon}"
URL_NTFY = "https://ntfy.sh/"

TAMANHO_MINIMO = 1.0  # polegadas
TOP_RANKING = 20
TOP_CLIMA = 10
SEM_GRANIZO = "Nenhum granizo relatado neste período"
RODAPE = ("Relatos preliminares. Áreas com pouca população podem ter menos "
          "relatos do que granizo real.")
ABAS = [("24h", "Últimas 24 horas"), ("7d", "Últimos 7 dias"),
        ("30d", "Últimos 30 dias"), ("ano", "Ano")]

# Previsoes dos proximos dias (SPC). Campos confirmados na fonte: LABEL,
# LABEL2, VALID_ISO, EXPIRE_ISO, stroke, fill. Dia 2 = so granizo;
# dia 3 em diante = qualquer tempo severo (granizo, vento ou tornado).
URL_SPC_FUTURO = [
    ("d2", "https://www.spc.noaa.gov/products/outlook/day2otlk_hail.nolyr.geojson", "granizo"),
    ("d3", "https://www.spc.noaa.gov/products/outlook/day3otlk_prob.nolyr.geojson", "severo"),
] + [("d%d" % n, "https://www.spc.noaa.gov/products/exper/day4-8/day%dprob.nolyr.geojson" % n,
      "severo") for n in range(4, 9)]
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
ROTULOS_SPC = {
    "predictability too low": "Previsibilidade baixa demais para apontar áreas",
    "potential too low": "Potencial baixo demais: nenhuma área de risco",
}
ANOS_HISTORICO = 5

ESTADOS = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska",
    "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "DC": "District of Columbia", "PR": "Puerto Rico",
}

# Uma cidade principal por estado + cidades extras pedidas.
# (Wichita, Oklahoma City e Denver ja sao a cidade principal do seu estado.)
CIDADES = [
    ("Birmingham", "AL", 33.5186, -86.8104), ("Anchorage", "AK", 61.2181, -149.9003),
    ("Phoenix", "AZ", 33.4484, -112.0740), ("Little Rock", "AR", 34.7465, -92.2896),
    ("Los Angeles", "CA", 34.0522, -118.2437), ("Denver", "CO", 39.7392, -104.9903),
    ("Bridgeport", "CT", 41.1792, -73.1894), ("Wilmington", "DE", 39.7447, -75.5484),
    ("Jacksonville", "FL", 30.3322, -81.6557), ("Atlanta", "GA", 33.7490, -84.3880),
    ("Honolulu", "HI", 21.3069, -157.8583), ("Boise", "ID", 43.6150, -116.2023),
    ("Chicago", "IL", 41.8781, -87.6298), ("Indianapolis", "IN", 39.7684, -86.1581),
    ("Des Moines", "IA", 41.5868, -93.6250), ("Wichita", "KS", 37.6872, -97.3301),
    ("Louisville", "KY", 38.2527, -85.7585), ("New Orleans", "LA", 29.9511, -90.0715),
    ("Portland", "ME", 43.6591, -70.2568), ("Baltimore", "MD", 39.2904, -76.6122),
    ("Boston", "MA", 42.3601, -71.0589), ("Detroit", "MI", 42.3314, -83.0458),
    ("Minneapolis", "MN", 44.9778, -93.2650), ("Jackson", "MS", 32.2988, -90.1848),
    ("Kansas City", "MO", 39.0997, -94.5786), ("Billings", "MT", 45.7833, -108.5007),
    ("Omaha", "NE", 41.2565, -95.9345), ("Las Vegas", "NV", 36.1699, -115.1398),
    ("Manchester", "NH", 42.9956, -71.4548), ("Newark", "NJ", 40.7357, -74.1724),
    ("Albuquerque", "NM", 35.0844, -106.6504), ("New York", "NY", 40.7128, -74.0060),
    ("Charlotte", "NC", 35.2271, -80.8431), ("Fargo", "ND", 46.8772, -96.7898),
    ("Columbus", "OH", 39.9612, -82.9988), ("Oklahoma City", "OK", 35.4676, -97.5164),
    ("Portland", "OR", 45.5152, -122.6784), ("Philadelphia", "PA", 39.9526, -75.1652),
    ("Providence", "RI", 41.8240, -71.4128), ("Charleston", "SC", 32.7765, -79.9311),
    ("Sioux Falls", "SD", 43.5446, -96.7311), ("Nashville", "TN", 36.1627, -86.7816),
    ("Houston", "TX", 29.7604, -95.3698), ("Salt Lake City", "UT", 40.7608, -111.8910),
    ("Burlington", "VT", 44.4759, -73.2121), ("Virginia Beach", "VA", 36.8529, -75.9780),
    ("Seattle", "WA", 47.6062, -122.3321), ("Charleston", "WV", 38.3498, -81.6326),
    ("Milwaukee", "WI", 43.0389, -87.9065), ("Cheyenne", "WY", 41.1400, -104.8202),
    # extras
    ("Austin", "TX", 30.2672, -97.7431), ("San Antonio", "TX", 29.4241, -98.4936),
    ("Pearland", "TX", 29.5636, -95.2860), ("Dallas", "TX", 32.7767, -96.7970),
]


# ---------------------------------------------------------------- tempo

def _domingo(ano, mes, n):
    """Dia do mes do n-esimo domingo."""
    d = datetime(ano, mes, 1, tzinfo=timezone.utc)
    primeiro = 1 + (6 - d.weekday()) % 7
    return primeiro + 7 * (n - 1)


def offset_texas(dt_utc):
    """Horas de diferenca do horario do Texas (Central) para UTC: -6 ou -5."""
    ano = dt_utc.year
    ini = datetime(ano, 3, _domingo(ano, 3, 2), 8, 0, tzinfo=timezone.utc)
    fim = datetime(ano, 11, _domingo(ano, 11, 1), 7, 0, tzinfo=timezone.utc)
    return -5 if ini <= dt_utc < fim else -6


def hora_texas(dt_utc):
    return dt_utc + timedelta(hours=offset_texas(dt_utc))


def inicio_do_ano_utc(agora):
    """1o de janeiro, 00:00 no horario do Texas, em UTC."""
    ano = hora_texas(agora).year
    return datetime(ano, 1, 1, 6, 0, tzinfo=timezone.utc)  # janeiro = CST = UTC-6


def periodos(agora):
    """Inicio (UTC) de cada aba."""
    return {
        "24h": agora - timedelta(hours=24),
        "7d": agora - timedelta(days=7),
        "30d": agora - timedelta(days=30),
        "ano": inicio_do_ano_utc(agora),
    }


def de_epoch(t):
    return datetime.fromtimestamp(t, tz=timezone.utc)


def fmt_data(t, com_ano=False):
    d = hora_texas(de_epoch(t) if not isinstance(t, datetime) else t)
    return d.strftime("%d/%m/%Y %H:%M" if com_ano else "%d/%m %H:%M")


def fmt_pol(m):
    return ("%.2f" % m).rstrip("0").rstrip(".").replace(".", ",") + '"'


# ---------------------------------------------------------------- relatos

def parse_lsr_csv(texto):
    """Le o CSV do IEM. Campos confirmados na fonte:
    VALID,VALID2,LAT,LON,MAG,WFO,TYPECODE,TYPETEXT,CITY,COUNTY,STATE,SOURCE,
    REMARK,UGC,UGCNAME,QUALIFIER  (VALID em UTC, MAG em polegadas)."""
    if not texto.lstrip().startswith("VALID,"):
        raise ValueError("resposta inesperada da fonte de relatos")
    relatos = []
    for lin in csv.DictReader(io.StringIO(texto)):
        try:
            if (lin.get("TYPETEXT") or "").strip().upper() != "HAIL":
                continue
            quando = datetime.strptime(lin["VALID"].strip(), "%Y%m%d%H%M")
            quando = quando.replace(tzinfo=timezone.utc)
            relatos.append({
                "t": int(quando.timestamp()),
                "lat": float(lin["LAT"]), "lon": float(lin["LON"]),
                "mag": float(lin["MAG"]),
                "cidade": (lin.get("CITY") or "").strip(),
                "condado": ((lin.get("COUNTY") or "").strip()
                            or (lin.get("UGCNAME") or "").strip() or "(sem condado)"),
                "uf": (lin.get("STATE") or "").strip().upper(),
            })
        except (KeyError, ValueError, TypeError):
            continue  # linha quebrada: ignora
    return relatos


def filtrar_tamanho(relatos, minimo=TAMANHO_MINIMO):
    return [r for r in relatos if r["mag"] >= minimo]


def remover_duplicados(relatos):
    """Mesmo condado, mesmo minuto e mesmo ponto = mesmo relato.
    Fica o de maior tamanho."""
    unicos = {}
    for r in relatos:
        chave = (r["uf"], r["condado"].lower(), r["t"],
                 round(r["lat"], 2), round(r["lon"], 2))
        if chave not in unicos or r["mag"] > unicos[chave]["mag"]:
            unicos[chave] = r
    return sorted(unicos.values(), key=lambda r: r["t"])


def nome_cidade(texto):
    """'3 SE Trinity' -> 'Trinity'."""
    return re.sub(r"^\d+(\.\d+)?\s+[NSEW]{1,3}\s+", "", texto or "").strip()


def ranking(relatos, inicio, fim, limite=TOP_RANKING):
    """Agrupa por condado + estado. Ordena por numero de relatos e
    desempata pelo maior tamanho."""
    ti, tf = inicio.timestamp(), fim.timestamp()
    grupos = {}
    for r in relatos:
        if ti <= r["t"] <= tf:
            grupos.setdefault((r["condado"], r["uf"]), []).append(r)
    linhas = []
    for (condado, uf), rs in grupos.items():
        cidades = Counter(c for c in (nome_cidade(r["cidade"]) for r in rs) if c)
        linhas.append({
            "condado": condado, "uf": uf,
            "cidade": cidades.most_common(1)[0][0] if cidades else "—",
            "relatos": len(rs),
            "maior": max(r["mag"] for r in rs),
            "ultimo": max(r["t"] for r in rs),
            "lat": round(sum(r["lat"] for r in rs) / len(rs), 4),
            "lon": round(sum(r["lon"] for r in rs) / len(rs), 4),
        })
    linhas.sort(key=lambda l: (-l["relatos"], -l["maior"], -l["ultimo"], l["condado"]))
    return linhas[:limite] if limite else linhas


def ranking_estados(relatos, inicio, fim):
    ti, tf = inicio.timestamp(), fim.timestamp()
    grupos = {}
    for r in relatos:
        if ti <= r["t"] <= tf:
            grupos.setdefault(r["uf"], []).append(r)
    linhas = [{
        "uf": uf, "nome": ESTADOS.get(uf, uf), "relatos": len(rs),
        "condados": len({r["condado"] for r in rs}),
        "maior": max(r["mag"] for r in rs),
        "ultimo": max(r["t"] for r in rs),
    } for uf, rs in grupos.items()]
    linhas.sort(key=lambda l: (-l["relatos"], -l["maior"], l["uf"]))
    return linhas


# ---------------------------------------------------------------- rede

def agente():
    repo = os.environ.get("GITHUB_REPOSITORY")
    contato = "https://github.com/" + repo if repo else "uso pessoal"
    return "RadarGranizoEUA/1.0 (%s)" % contato


def http_get(url, tentativas=3, espera=2.0, timeout=45):
    """GET com User-Agent e novas tentativas em caso de erro."""
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": agente(),
                "Accept": "application/geo+json, application/json, text/csv, */*",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:  # rede, HTTP 5xx, tempo esgotado...
            erro = e
            if i < tentativas - 1:
                time.sleep(espera * (i + 1))
    raise RuntimeError("falha ao acessar %s: %s" % (url.split("?")[0], erro))


def baixar_lsr(inicio, fim):
    params = urllib.parse.urlencode({
        "sts": inicio.strftime("%Y-%m-%dT%H:%MZ"),
        "ets": fim.strftime("%Y-%m-%dT%H:%MZ"),
        "type": "HAIL", "magge": "1", "fmt": "csv",
    })
    return http_get(URL_LSR + "?" + params, timeout=120)


def baixar_spc():
    return http_get(URL_SPC)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def de_iso(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _compactar(relatos):
    return [[r["t"], r["lat"], r["lon"], r["mag"], r["cidade"], r["condado"], r["uf"]]
            for r in relatos]


def _expandir(lista):
    return [{"t": a[0], "lat": a[1], "lon": a[2], "mag": a[3],
             "cidade": a[4], "condado": a[5], "uf": a[6]} for a in lista]


def obter_lsr(estado, agora, baixar=baixar_lsr):
    """Devolve (relatos de 1\"+ sem duplicados, aviso ou None).
    Se a fonte falhar, usa o ultimo dado bom guardado."""
    try:
        texto = baixar(inicio_do_ano_utc(agora), agora + timedelta(hours=1))
        relatos = remover_duplicados(filtrar_tamanho(parse_lsr_csv(texto)))
        estado["lsr"] = {"ok_em": iso(agora), "relatos": _compactar(relatos)}
        return relatos, None
    except Exception as e:
        print("AVISO: relatos de granizo indisponiveis:", e)
        guardado = estado.get("lsr")
        if guardado:
            return _expandir(guardado["relatos"]), (
                "A fonte de relatos de granizo está fora do ar. Mostrando os "
                "últimos dados bons, de %s (horário do Texas)."
                % fmt_data(de_iso(guardado["ok_em"]), True))
        return [], ("A fonte de relatos de granizo está fora do ar e ainda não "
                    "há dados guardados.")


def obter_spc(estado, agora, baixar=baixar_spc):
    """Devolve (geojson ou None, aviso ou None)."""
    try:
        gj = json.loads(baixar())
        if gj.get("type") != "FeatureCollection" or not isinstance(gj.get("features"), list):
            raise ValueError("formato inesperado da previsao")
        estado["spc"] = {"ok_em": iso(agora), "geojson": gj}
        return gj, None
    except Exception as e:
        print("AVISO: previsao de granizo indisponivel:", e)
        guardado = estado.get("spc")
        if guardado:
            return guardado["geojson"], (
                "A fonte da previsão de granizo está fora do ar. Mostrando a "
                "última previsão boa, de %s (horário do Texas)."
                % fmt_data(de_iso(guardado["ok_em"]), True))
        return None, ("A fonte da previsão de granizo está fora do ar e ainda "
                      "não há previsão guardada.")


def obter_previsoes_futuras(estado, agora, baixar=http_get):
    """Previsoes de amanha ate o dia 8. Devolve (lista, aviso ou None).
    Cada item: chave, tipo, geojson (ou None), dia 'AAAA-MM-DD', obs."""
    guardado = estado.setdefault("prev", {})
    saida, falhas = [], 0
    limite = agora.strftime("%Y-%m-%dT%H:%M")
    for chave, url, tipo in URL_SPC_FUTURO:
        item = {"chave": chave, "tipo": tipo, "geojson": None, "dia": None, "obs": None}
        try:
            gj = json.loads(baixar(url))
            if gj.get("type") != "FeatureCollection" or not isinstance(gj.get("features"), list):
                raise ValueError("formato inesperado")
            guardado[chave] = {"ok_em": iso(agora), "geojson": gj}
        except Exception as ex:
            falhas += 1
            print("AVISO: previsao %s indisponivel: %s" % (chave, ex))
            gj = (guardado.get(chave) or {}).get("geojson")
        if gj is None:
            item["obs"] = "Previsão indisponível agora."
        else:
            props = [(f.get("properties") or {}) for f in gj["features"]]
            vence = max([p.get("EXPIRE_ISO") or "" for p in props] or [""])
            inicio = min([p["VALID_ISO"] for p in props if p.get("VALID_ISO")] or [""])
            if vence and vence[:16] < limite:
                item["obs"] = "A fonte ainda não publicou previsão atual para este dia."
                guardado.pop(chave, None)
            else:
                item["geojson"] = gj
                item["dia"] = inicio[:10] or None
                for p in props:
                    texto = ROTULOS_SPC.get(str(p.get("LABEL") or "").strip().lower())
                    if texto:
                        item["obs"] = texto
        saida.append(item)
    aviso = None
    if falhas:
        aviso = ("A fonte das previsões dos próximos dias falhou em %d de %d dias. "
                 "Onde havia, aparece a última previsão boa." % (falhas, len(URL_SPC_FUTURO)))
    return saida, aviso


def nome_do_dia(item):
    n = int(item["chave"][1:])
    if not item.get("dia"):
        return "Amanhã" if n == 2 else "Daqui a %d dias" % (n - 1)
    d = datetime.strptime(item["dia"], "%Y-%m-%d")
    texto = "%s %s" % (DIAS_SEMANA[d.weekday()], d.strftime("%d/%m"))
    return "Amanhã · " + texto if n == 2 else texto


def _anos_atras(dt, n):
    try:
        return dt.replace(year=dt.year - n)
    except ValueError:  # 29 de fevereiro
        return dt.replace(year=dt.year - n, day=28)


def obter_historico(estado, agora, baixar=baixar_lsr, anos=ANOS_HISTORICO):
    """Onde caiu granizo de 1\"+ nos proximos 30 dias do calendario, nos ultimos
    anos. Nao e previsao: e o que costuma acontecer nesta epoca.
    Refaz a conta uma vez por semana. Devolve (historico ou None, aviso ou None)."""
    guardado = estado.get("hist")
    if guardado and de_iso(guardado["ok_em"]) > agora - timedelta(days=6):
        return guardado, None
    try:
        por_uf, por_condado = {}, {}
        for n in range(1, anos + 1):
            ini = _anos_atras(agora, n)
            rs = remover_duplicados(filtrar_tamanho(parse_lsr_csv(
                baixar(ini, ini + timedelta(days=30)))))
            for r in rs:
                for tabela, chave in ((por_uf, r["uf"]), (por_condado, (r["condado"], r["uf"]))):
                    d = tabela.setdefault(chave, {"relatos": 0, "anos": set(), "maior": 0})
                    d["relatos"] += 1
                    d["anos"].add(ini.year)
                    d["maior"] = max(d["maior"], r["mag"])
            time.sleep(0.5)
        ordem = lambda kv: (-kv[1]["relatos"], -len(kv[1]["anos"]), -kv[1]["maior"], str(kv[0]))
        hist = {
            "ok_em": iso(agora), "anos": anos,
            "de": hora_texas(agora).strftime("%d/%m"),
            "ate": hora_texas(agora + timedelta(days=30)).strftime("%d/%m"),
            "estados": [{"uf": uf, "nome": ESTADOS.get(uf, uf), "relatos": d["relatos"],
                         "anos": len(d["anos"]), "maior": d["maior"]}
                        for uf, d in sorted(por_uf.items(), key=ordem)],
            "condados": [{"condado": c, "uf": uf, "relatos": d["relatos"],
                          "anos": len(d["anos"]), "maior": d["maior"]}
                         for (c, uf), d in sorted(por_condado.items(), key=ordem)[:15]],
        }
        estado["hist"] = hist
        return hist, None
    except Exception as ex:
        print("AVISO: historico indisponivel:", ex)
        if guardado:
            return guardado, ("A fonte do histórico do próximo mês falhou. Mostrando a "
                              "última conta boa, de %s (horário do Texas)."
                              % fmt_data(de_iso(guardado["ok_em"]), True))
        return None, "A fonte do histórico do próximo mês está fora do ar."


# ---------------------------------------------------------------- previsao SPC

def _prob(feature):
    p = feature.get("properties") or {}
    try:
        return int(round(float(p.get("LABEL")) * 100))
    except (TypeError, ValueError):
        return None  # areas sem porcentagem (ex.: granizo significativo)


def _no_anel(lon, lat, anel):
    dentro = False
    j = len(anel) - 1
    for i in range(len(anel)):
        xi, yi = anel[i][0], anel[i][1]
        xj, yj = anel[j][0], anel[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            dentro = not dentro
        j = i
    return dentro


def _no_poligono(lon, lat, poligono):
    if not poligono or not _no_anel(lon, lat, poligono[0]):
        return False
    return not any(_no_anel(lon, lat, furo) for furo in poligono[1:])


def _poligonos(feature):
    g = feature.get("geometry") or {}
    if g.get("type") == "Polygon":
        return [g.get("coordinates") or []]
    if g.get("type") == "MultiPolygon":
        return g.get("coordinates") or []
    return []


def prob_granizo(spc, lat, lon):
    """Maior probabilidade (%) de granizo hoje no ponto. 0 = fora das areas.
    None = previsao indisponivel."""
    if spc is None:
        return None
    maior = 0
    for f in spc.get("features", []):
        p = _prob(f)
        if p and p > maior and any(_no_poligono(lon, lat, pg) for pg in _poligonos(f)):
            maior = p
    return maior


def prob_maxima(spc):
    if spc is None:
        return None
    return max([_prob(f) or 0 for f in spc.get("features", [])] or [0])


def areas_de_chance(spc):
    """Lista [(prob, [cidades monitoradas dentro])], da maior chance para a menor."""
    if spc is None:
        return []
    por_cidade = [(prob_granizo(spc, la, lo), "%s %s" % (n, uf)) for n, uf, la, lo in CIDADES]
    niveis = sorted({_prob(f) for f in spc.get("features", []) if _prob(f)}, reverse=True)
    saida = []
    for nivel in niveis:
        nomes = [nome for p, nome in por_cidade if p == nivel]
        if not nomes:  # nenhuma cidade monitorada dentro: aponta a mais proxima
            pts = [pt for f in spc["features"] if _prob(f) == nivel
                   for pg in _poligonos(f) if pg for pt in pg[0]]
            if pts:
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                perto = min(CIDADES, key=lambda c: (c[2] - cy) ** 2 + (c[3] - cx) ** 2)
                nomes = ["perto de %s %s" % (perto[0], perto[1])]
        saida.append((nivel, nomes))
    return saida


# ---------------------------------------------------------------- clima (NWS)

PERIODOS_PT = {
    "today": "Hoje", "tonight": "Hoje à noite", "overnight": "Madrugada",
    "this afternoon": "Esta tarde", "this evening": "Esta noite",
    "this morning": "Esta manhã", "rest of today": "Resto do dia",
    "rest of tonight": "Resto da noite",
}
CONDICOES_PT = {
    "sunny": "Ensolarado", "clear": "Céu limpo", "cloudy": "Nublado",
    "mostly sunny": "Predomínio de sol", "partly sunny": "Sol entre nuvens",
    "mostly cloudy": "Muito nublado", "partly cloudy": "Parcialmente nublado",
    "mostly clear": "Quase sem nuvens", "fair": "Tempo bom",
    "rain": "Chuva", "light rain": "Chuva fraca", "heavy rain": "Chuva forte",
    "rain showers": "Pancadas de chuva", "showers": "Pancadas de chuva",
    "showers and thunderstorms": "Pancadas de chuva e trovoadas",
    "thunderstorms": "Trovoadas", "severe thunderstorms": "Trovoadas severas",
    "drizzle": "Garoa", "fog": "Neblina", "dense fog": "Neblina densa",
    "snow": "Neve", "light snow": "Neve fraca", "heavy snow": "Neve forte",
    "snow showers": "Pancadas de neve", "rain and snow": "Chuva e neve",
    "rain and snow showers": "Pancadas de chuva e neve",
    "freezing rain": "Chuva congelante", "freezing drizzle": "Garoa congelante",
    "sleet": "Chuva com gelo", "wintry mix": "Mistura de chuva, neve e gelo",
    "frost": "Geada", "haze": "Névoa seca", "smoke": "Fumaça",
    "windy": "Ventania", "breezy": "Com brisa", "blustery": "Vento forte",
    "hot": "Muito quente", "cold": "Muito frio", "blowing snow": "Neve com vento",
    "blowing dust": "Poeira com vento",
}
PREFIXOS_PT = [
    ("slight chance ", "Pequena chance de %s"), ("chance ", "Chance de %s"),
    ("patchy ", "%s em alguns pontos"), ("areas of ", "Áreas de %s"),
    ("isolated ", "%s isoladas"), ("scattered ", "%s espalhadas"),
    ("widespread ", "%s generalizada"),
]


def _traduzir_trecho(t):
    t = t.strip()
    b = t.lower()
    if b in CONDICOES_PT:
        return CONDICOES_PT[b]
    if b.endswith(" likely") and b[:-7] in CONDICOES_PT:
        return CONDICOES_PT[b[:-7]] + " provável"
    for pref, molde in PREFIXOS_PT:
        if b.startswith(pref) and b[len(pref):] in CONDICOES_PT:
            nucleo = CONDICOES_PT[b[len(pref):]]
            return molde % (nucleo if molde.startswith("%s") else nucleo.lower())
    return t  # nao sei traduzir: deixa o original


def traduzir_condicao(texto):
    partes = re.split(r"\s+then\s+", texto or "", flags=re.I)
    trechos = [_traduzir_trecho(p) for p in partes if p.strip()]
    trechos = trechos[:1] + [t[:1].lower() + t[1:] for t in trechos[1:]]
    return " e depois ".join(trechos) or "—"


class ClienteNWS:
    """Busca /points (com cache) e depois a URL 'forecast' devolvida."""

    def __init__(self, cache_points, http=http_get, pausa=0.35):
        self.cache = cache_points
        self.http = http
        self.pausa = pausa

    def _json(self, url):
        time.sleep(self.pausa)  # limite de velocidade
        return json.loads(self.http(url))

    def previsao(self, lat, lon, hoje):
        chave = "%.4f,%.4f" % (lat, lon)
        item = self.cache.get(chave)
        if not item:
            p = self._json(URL_NWS_POINTS.format(lat="%.4f" % lat, lon="%.4f" % lon))
            item = {"f": p["properties"]["forecast"]}
            if not item["f"]:
                raise ValueError("ponto sem previsao")
            self.cache[chave] = item
        item["u"] = hoje
        try:
            dados = self._json(item["f"])
        except Exception:
            self.cache.pop(chave, None)  # a grade pode ter mudado: refaz na proxima
            raise
        per = dados["properties"]["periods"][0]
        chuva = (per.get("probabilityOfPrecipitation") or {}).get("value")
        return {
            "periodo": PERIODOS_PT.get((per.get("name") or "").lower(), per.get("name") or ""),
            "temp": per.get("temperature"),
            "unidade": per.get("temperatureUnit") or "F",
            "cond": traduzir_condicao(per.get("shortForecast")),
            "chuva": 0 if chuva is None else chuva,
            "vento": ("%s %s" % (per.get("windDirection") or "", per.get("windSpeed") or "")
                      ).strip().replace(" to ", " a "),
        }


def montar_locais(rankings):
    """Cidades fixas + local de cada condado do top 10 de cada aba."""
    locais = [{"nome": n, "uf": uf, "lat": la, "lon": lo, "tipo": "cidade"}
              for n, uf, la, lo in CIDADES]
    vistos = set()
    for aba, _ in ABAS:
        for l in rankings[aba][:TOP_CLIMA]:
            if (l["condado"], l["uf"]) in vistos:
                continue
            vistos.add((l["condado"], l["uf"]))
            locais.append({"nome": "Condado de " + l["condado"], "uf": l["uf"],
                           "lat": l["lat"], "lon": l["lon"], "tipo": "condado",
                           "perto": l["cidade"]})
    return locais


def obter_clima(locais, estado, agora, cliente=None):
    """Preenche o clima de cada local. Se um local falhar, usa o ultimo dado bom dele."""
    cache_points = estado.setdefault("points", {})
    guardado = estado.get("clima", {})
    cliente = cliente or ClienteNWS(cache_points)
    hoje = agora.strftime("%Y-%m-%d")
    novo, falhas = {}, 0
    for loc in locais:
        chave = "%.4f,%.4f" % (loc["lat"], loc["lon"])
        try:
            c = cliente.previsao(loc["lat"], loc["lon"], hoje)
            c["ok_em"] = iso(agora)
            novo[chave] = c
            loc["clima"] = c
        except Exception as e:
            falhas += 1
            print("AVISO: clima indisponivel para %s %s: %s" % (loc["nome"], loc["uf"], e))
            if chave in guardado:
                novo[chave] = guardado[chave]
                loc["clima"] = dict(guardado[chave], antigo=True)
            else:
                loc["clima"] = None
    estado["clima"] = novo
    limite = (agora - timedelta(days=45)).strftime("%Y-%m-%d")
    for k in [k for k, v in cache_points.items() if v.get("u", "") < limite]:
        del cache_points[k]
    aviso = None
    if falhas:
        aviso = ("O serviço de clima falhou em %d de %d locais. Nesses locais "
                 "aparece o último dado bom, com a data dele." % (falhas, len(locais)))
    return aviso


# ---------------------------------------------------------------- estado guardado

def carregar_estado(caminho=ARQ_DADOS):
    try:
        with open(caminho, encoding="utf-8") as f:
            txt = f.read().strip()
        if txt.startswith(PREFIXO_JS):
            return json.loads(txt[len(PREFIXO_JS):].rstrip(";")).get("estado", {})
    except (OSError, ValueError):
        pass
    return {}


# ---------------------------------------------------------------- pagina

def e(x):
    return html.escape(str(x), quote=True)


def cor_tamanho(m):
    if m >= 3:
        return "#7a00c8"
    if m >= 2:
        return "#d40000"
    if m >= 1.5:
        return "#ff7a00"
    return "#f5c400"


def html_ranking(linhas):
    if not linhas:
        return '<p class="vazio">%s</p>' % SEM_GRANIZO
    corpo = "".join(
        "<tr><td class=n>%d</td><td><b>%s</b></td><td>%s</td><td>%s</td>"
        "<td class=n><b>%d</b></td>"
        "<td class=n><span class=bola style=\"background:%s\"></span>%s</td>"
        "<td class=n>%s</td></tr>" % (
            i, e(l["condado"]), e(l["uf"]), e(l["cidade"]), l["relatos"],
            cor_tamanho(l["maior"]), e(fmt_pol(l["maior"])), e(fmt_data(l["ultimo"])))
        for i, l in enumerate(linhas, 1))
    return ('<div class="rolagem"><table><thead><tr><th>#</th><th>Condado</th>'
            '<th>Estado</th><th>Cidade mais citada</th><th>Relatos</th>'
            '<th>Maior pedra</th><th>Último relato</th></tr></thead><tbody>'
            + corpo + "</tbody></table></div>")


def html_estados(linhas):
    if not linhas:
        return '<p class="vazio">%s</p>' % SEM_GRANIZO
    corpo = "".join(
        "<tr><td class=n>%d</td><td><b>%s</b> (%s)</td><td class=n><b>%d</b></td>"
        "<td class=n>%d</td>"
        "<td class=n><span class=bola style=\"background:%s\"></span>%s</td>"
        "<td class=n>%s</td></tr>" % (
            i, e(l["nome"]), e(l["uf"]), l["relatos"], l["condados"],
            cor_tamanho(l["maior"]), e(fmt_pol(l["maior"])), e(fmt_data(l["ultimo"])))
        for i, l in enumerate(linhas, 1))
    return ('<div class="rolagem"><table><thead><tr><th>#</th><th>Estado</th>'
            '<th>Relatos</th><th>Condados</th><th>Maior pedra</th>'
            '<th>Último relato</th></tr></thead><tbody>' + corpo + "</tbody></table></div>")


def html_clima(locais, spc):
    cartoes = []
    for loc in locais:
        c = loc.get("clima")
        p = prob_granizo(spc, loc["lat"], loc["lon"])
        if p is None:
            granizo, classe = "sem previsão", ""
        elif p == 0:
            granizo, classe = "menos de 5%", ""
        else:
            granizo, classe = "%d%%" % p, " alerta" if p >= 15 else " atencao"
        estado_nome = ESTADOS.get(loc["uf"], loc["uf"])
        busca = " ".join([loc["nome"], loc["uf"], estado_nome, loc.get("perto", "")]).lower()
        titulo = "%s, %s" % (e(loc["nome"]), e(loc["uf"]))
        sub = e(estado_nome)
        if loc["tipo"] == "condado":
            sub += " · no ranking de granizo"
            if loc.get("perto") and loc["perto"] != "—":
                sub += " · perto de " + e(loc["perto"])
        if c:
            temp = "—"
            if c.get("temp") is not None:
                temp = "%s°%s" % (c["temp"], e(c["unidade"]))
                if c["unidade"] == "F":
                    temp += " <small>(%d°C)</small>" % round((c["temp"] - 32) * 5 / 9)
            antigo = ""
            if c.get("antigo"):
                antigo = ('<p class="antigo">Dado antigo, de %s</p>'
                          % e(fmt_data(de_iso(c["ok_em"]), True)))
            corpo = (
                '<p class="temp">%s</p><p class="cond">%s <small>(%s)</small></p>%s'
                '<dl><dt>Chuva</dt><dd>%s%%</dd><dt>Vento</dt><dd>%s</dd>'
                '<dt>Granizo hoje</dt><dd class="g%s">%s</dd></dl>' % (
                    temp, e(c["cond"]), e(c["periodo"] or "agora"), antigo,
                    e(c["chuva"]), e(c["vento"] or "—"), classe, e(granizo)))
        else:
            corpo = ('<p class="cond">Clima indisponível agora</p><dl><dt>Granizo hoje</dt>'
                     '<dd class="g%s">%s</dd></dl>' % (classe, e(granizo)))
        cartoes.append('<article class="cartao%s" data-busca="%s"><h3>%s</h3>'
                       '<p class="sub">%s</p>%s</article>'
                       % (classe, e(busca), titulo, sub, corpo))
    return "".join(cartoes)


def html_previsoes(previsoes):
    if not previsoes:
        return '<p class="vazio">Previsão dos próximos dias indisponível agora</p>'
    cartoes = []
    sem = [p for p in previsoes if p["geojson"] is None]
    for item in previsoes:
        gj = item["geojson"]
        if gj is None and len(sem) > 1:
            if item is sem[0]:
                cartoes.append(
                    '<article class="cartao"><h3>Daqui a %d a %d dias</h3><p class="sub">Chance de '
                    'tempo severo (granizo, vento ou tornado)</p><p class="cond">%s</p></article>'
                    % (int(sem[0]["chave"][1:]) - 1, int(sem[-1]["chave"][1:]) - 1,
                       e(item["obs"] or "Previsão indisponível agora.")))
            continue
        tipo = ("Chance de granizo" if item["tipo"] == "granizo"
                else "Chance de tempo severo (granizo, vento ou tornado)")
        pmax = prob_maxima(gj) or 0
        classe = " alerta" if pmax >= 15 else (" atencao" if pmax else "")
        linhas = []
        if gj is not None:
            for nivel, nomes in areas_de_chance(gj):
                extra = " e mais %d" % (len(nomes) - 8) if len(nomes) > 8 else ""
                linhas.append("<p><b>%d%%:</b> %s%s</p>" % (nivel, e(", ".join(nomes[:8])), extra))
        if not linhas:
            padrao = "Nenhuma área de risco marcada para este dia" if gj is not None else ""
            linhas.append('<p class="cond">%s</p>' % e(item["obs"] or padrao))
        cartoes.append('<article class="cartao%s"><h3>%s</h3><p class="sub">%s</p>%s</article>'
                       % (classe, e(nome_do_dia(item)), e(tipo), "".join(linhas)))
    return '<div class="cartoes">%s</div>' % "".join(cartoes)


def html_historico(hist):
    nota = ('<p class="nota">Não existe previsão confiável de granizo para 30 dias. '
            'O que dá para saber é onde costuma cair nesta época do ano.</p>')
    if not hist:
        return nota + '<p class="vazio">Histórico indisponível agora</p>'
    intro = ('<p class="nota">Granizo de 1" ou mais relatado entre <b>%s e %s</b> nos '
             'últimos %d anos. Calculado em %s.</p>'
             % (e(hist["de"]), e(hist["ate"]), hist["anos"],
                e(fmt_data(de_iso(hist["ok_em"]), True))))
    if not hist["estados"]:
        return nota + intro + ('<p class="vazio">Nenhum granizo relatado nesta época nos '
                               'últimos %d anos</p>' % hist["anos"])

    def tabela(titulo, colunas, linhas):
        return ('<h3 class="sub-titulo">%s</h3><div class="rolagem"><table><thead><tr>%s</tr>'
                '</thead><tbody>%s</tbody></table></div>'
                % (titulo, "".join("<th>%s</th>" % c for c in colunas), "".join(linhas)))

    def fim(l):
        return ("<td class=n><b>%d</b></td><td class=n>%d de %d</td>"
                "<td class=n><span class=bola style=\"background:%s\"></span>%s</td></tr>"
                % (l["relatos"], l["anos"], hist["anos"], cor_tamanho(l["maior"]),
                   e(fmt_pol(l["maior"]))))

    estados = ["<tr><td class=n>%d</td><td><b>%s</b> (%s)</td>%s"
               % (i, e(l["nome"]), e(l["uf"]), fim(l))
               for i, l in enumerate(hist["estados"][:15], 1)]
    condados = ["<tr><td class=n>%d</td><td><b>%s</b></td><td>%s</td>%s"
                % (i, e(l["condado"]), e(l["uf"]), fim(l))
                for i, l in enumerate(hist["condados"], 1)]
    return (nota + intro
            + tabela("Estados", ["#", "Estado", "Relatos", "Anos com granizo", "Maior pedra"], estados)
            + tabela("Condados", ["#", "Condado", "Estado", "Relatos", "Anos com granizo",
                                  "Maior pedra"], condados))


MODELO = r"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Radar de Granizo EUA</title>
<link rel="manifest" href="manifest.webmanifest">
<meta name="theme-color" content="#0b1f3a">
<link rel="icon" href="icone-192.png">
<link rel="apple-touch-icon" href="icone-192.png">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:#fff;color:#0b0b0b;font:17px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
header{background:#0b1f3a;color:#fff;padding:14px 16px}
header h1{margin:0;font-size:1.45rem;line-height:1.2}
header p{margin:4px 0 0;font-size:1rem;font-weight:600;color:#ffe45c}
main{max-width:1100px;margin:0 auto;padding:0 12px 24px}
h2{font-size:1.25rem;margin:26px 0 10px;border-bottom:3px solid #0b1f3a;padding-bottom:4px}
.aviso{background:#fff0c2;border:3px solid #b35c00;color:#3d2000;font-weight:700;padding:10px 12px;margin:12px 0 0;border-radius:8px}
.resumo{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px}
.resumo div{border:2px solid #0b1f3a;border-radius:10px;padding:8px 6px;text-align:center}
.resumo b{display:block;font-size:1.6rem;line-height:1.1}
.resumo span{font-size:.85rem;font-weight:600}
.resumo .forte{background:#b00000;border-color:#b00000;color:#fff}
.abas{display:flex;gap:6px;margin:16px 0 10px;position:sticky;top:0;background:#fff;padding:6px 0;z-index:1000}
.abas button{flex:1;font:inherit;font-weight:700;padding:12px 4px;border:2px solid #0b1f3a;background:#fff;color:#0b1f3a;border-radius:10px;cursor:pointer}
.abas button[aria-selected=true]{background:#0b1f3a;color:#fff}
.opcoes{display:flex;flex-wrap:wrap;gap:8px 18px;align-items:center;margin:0 0 10px;font-weight:700}
.opcoes label{display:inline-flex;align-items:center;gap:8px;min-height:44px}
.opcoes input[type=checkbox]{width:24px;height:24px;accent-color:#0b1f3a}
.opcoes select{font:inherit;font-weight:700;padding:8px 10px;border:2px solid #0b1f3a;border-radius:10px;background:#fff;color:#0b1f3a}
#nota-tamanho,.nota,.conta{margin:0 0 8px;font-size:.95rem;font-weight:600}
.conta{margin-top:8px}
.sub-titulo{font-size:1.05rem;margin:14px 0 6px}
.botao{font:inherit;font-weight:700;width:100%;padding:12px;margin-top:6px;border:2px solid #0b1f3a;background:#0b1f3a;color:#fff;border-radius:10px;cursor:pointer}
#lista-relatos tbody tr{cursor:pointer}
.abas button{font-size:.95rem}
.rotulo{width:0!important;height:0!important}
.rotulo span{position:absolute;transform:translate(-50%,-50%);border:2px solid #000;border-radius:11px;padding:0 5px;font:800 13px/18px system-ui,Arial,sans-serif;white-space:nowrap;color:#000}
.rotulo.escuro span{color:#fff}
#mapa{height:58vh;min-height:320px;max-height:560px;border:2px solid #0b1f3a;border-radius:10px;background:#e8eef5}
.legenda{display:flex;flex-wrap:wrap;gap:4px 14px;margin:8px 0 0;font-size:.92rem;font-weight:600}
.legenda span{display:inline-flex;align-items:center;gap:5px}
.bola{display:inline-block;width:14px;height:14px;border-radius:50%;border:2px solid #000;margin-right:5px;vertical-align:-2px}
.quadro{display:inline-block;width:18px;height:14px;border:2px solid}
.rolagem{overflow-x:auto;border:2px solid #0b1f3a;border-radius:10px}
table{border-collapse:collapse;width:100%;min-width:640px;font-size:1rem}
th{background:#0b1f3a;color:#fff;text-align:left;padding:9px 8px;white-space:nowrap}
td{padding:9px 8px;border-top:1px solid #9aa7b8;white-space:nowrap}
tbody tr:nth-child(even){background:#eef2f7}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.vazio{border:2px dashed #0b1f3a;border-radius:10px;padding:18px 12px;text-align:center;font-weight:700;font-size:1.1rem;margin:0}
.painel h3.titulo{margin:0 0 8px;font-size:1.1rem}
#busca{width:100%;font:inherit;padding:13px 12px;border:2px solid #0b1f3a;border-radius:10px;margin-bottom:10px}
.cartoes{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.cartao{border:2px solid #0b1f3a;border-radius:10px;padding:10px 12px}
.cartao.atencao{border-color:#b35c00;background:#fff6dc}
.cartao.alerta{border-color:#b00000;background:#ffe3e3}
.cartao h3{margin:0;font-size:1.1rem}
.cartao p{margin:2px 0}
.cartao .sub{font-size:.85rem;color:#333}
.cartao .temp{font-size:1.7rem;font-weight:800;line-height:1.2}
.cartao .cond{font-weight:600}
.cartao .antigo{color:#8a0000;font-weight:700;font-size:.9rem}
.cartao dl{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin:6px 0 0}
.cartao dt{font-weight:600}.cartao dd{margin:0;text-align:right;font-weight:700}
dd.g.atencao{color:#8a4500}dd.g.alerta{color:#b00000}
footer{background:#0b1f3a;color:#fff;padding:16px;font-size:.95rem;text-align:center}
footer a{color:#ffe45c}
@media (max-width:480px){body{font-size:16px}.resumo b{font-size:1.35rem}}
</style>
</head>
<body>
<header>
<h1>Radar de Granizo EUA</h1>
<p>Atualizado em __ATUALIZADO__ (horário do Texas)</p>
</header>
<main>
__AVISOS__
<div class="resumo">__RESUMO__</div>

<div class="abas" role="tablist">__BOTOES__</div>

<div class="opcoes">
<label><input type="checkbox" id="ver-tamanho"> Mostrar tamanho das pedras no mapa</label>
<label>Tamanho mínimo
<select id="minimo"><option value="1">1"</option><option value="1.5">1,5"</option><option value="2">2"</option><option value="3">3"</option></select></label>
<label>Previsão no mapa
<select id="prev-mapa"><option value="d1">Hoje</option></select></label>
</div>
<p id="nota-tamanho" hidden></p>
<div id="mapa"></div>
<div class="legenda">
<span><i class="bola" style="background:#f5c400"></i>1" a 1,49"</span>
<span><i class="bola" style="background:#ff7a00"></i>1,5" a 1,99"</span>
<span><i class="bola" style="background:#d40000"></i>2" a 2,99"</span>
<span><i class="bola" style="background:#7a00c8"></i>3" ou mais</span>
<span id="legenda-prev">__LEGENDA_SPC__</span>
</div>

<h2>Ranking por condado</h2>
__PAINEIS__

<h2>Onde caiu granizo</h2>
<div class="opcoes"><label>Ordenar por
<select id="ordem"><option value="recente">Mais recentes</option><option value="maior">Maiores pedras</option></select></label></div>
<div id="lista-relatos"><p class="vazio">Carregando a lista de lugares…</p></div>
<button id="mais-relatos" class="botao" hidden>Mostrar mais lugares</button>

<h2>Previsão para os próximos dias</h2>
__PREVISOES__

<h2>Próximo mês: o que costuma acontecer</h2>
__HISTORICO__

<h2>Ranking por estado no ano</h2>
__ESTADOS__

<h2>Clima por área</h2>
<input id="busca" type="search" placeholder="Buscar cidade ou estado (ex.: Dallas, Texas, OK)" aria-label="Buscar cidade ou estado">
<div class="cartoes" id="cartoes">__CLIMA__</div>
<p class="vazio" id="sem-busca" hidden>Nenhum local encontrado para essa busca</p>
</main>
<footer>
<p>__RODAPE__</p>
<p>Fontes: Iowa Environmental Mesonet (relatos), NOAA Storm Prediction Center (previsão de granizo), National Weather Service (clima). Mapa © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>.</p>
</footer>
<script src="dados.js?v=__VERSAO__"></script>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
(function(){
  var D = window.DADOS || {}, abaAtual = '24h', mapa = null, camada = null;
  function cor(m){return m>=3?'#7a00c8':m>=2?'#d40000':m>=1.5?'#ff7a00':'#f5c400';}
  function txt(s){var d=document.createElement('div');d.textContent=s==null?'':s;return d.innerHTML;}
  function pol(m){return String(m).replace('.',',')+'"';}
  function data(t){
    var d=new Date((t+D.offsetTexas*3600)*1000), z=function(n){return (n<10?'0':'')+n;};
    return z(d.getUTCDate())+'/'+z(d.getUTCMonth()+1)+' '+z(d.getUTCHours())+':'+z(d.getUTCMinutes());
  }
  function desenhar(){
    if(!mapa) return;
    if(camada) camada.remove();
    camada = L.layerGroup().addTo(mapa);
    var ini = (D.inicios||{})[abaAtual]||0;
    var min = parseFloat(selMin.value)||1, comTamanho = chkTam.checked, LIMITE = 250;
    var rs = ((D.estado&&D.estado.lsr&&D.estado.lsr.relatos)||[]).filter(function(r){return r[0]>=ini&&r[3]>=min;});
    rs.sort(function(a,b){return a[3]-b[3];});
    var rotulados = {};
    if(comTamanho){
      var area = mapa.getBounds(), visiveis = rs.filter(function(r){return area.contains([r[1],r[2]]);});
      visiveis.slice(-LIMITE).forEach(function(r){rotulados[r[0]+'|'+r[1]+'|'+r[2]]=1;});
      nota.hidden = false;
      nota.textContent = !visiveis.length ? 'Nenhuma pedra deste tamanho nesta área do mapa.' :
        visiveis.length>LIMITE ? 'Mostrando o tamanho das '+LIMITE+' maiores pedras desta área. Aproxime o mapa para ver as outras.' :
        'Tamanho em polegadas de cada pedra relatada nesta área.';
    } else nota.hidden = true;
    rs.forEach(function(r){
      var m;
      if(rotulados[r[0]+'|'+r[1]+'|'+r[2]]){
        m = L.marker([r[1],r[2]],{icon:L.divIcon({className:'rotulo'+(r[3]>=2?' escuro':''),iconSize:null,
          html:'<span style="background:'+cor(r[3])+'">'+pol(r[3])+'</span>'}),zIndexOffset:Math.round(r[3]*100)});
      } else {
        m = L.circleMarker([r[1],r[2]],{radius:r[3]>=3?9:r[3]>=2?8:r[3]>=1.5?7:6,color:'#000',weight:1.5,fillColor:cor(r[3]),fillOpacity:.95});
      }
      m.bindPopup('<b>'+pol(r[3])+'</b> · '+txt(r[4])+'<br>'+txt(r[5])+', '+txt(r[6])+'<br>'+data(r[0])+' (Texas)').addTo(camada);
    });
  }
  var chkTam = document.getElementById('ver-tamanho'), selMin = document.getElementById('minimo'), nota = document.getElementById('nota-tamanho');
  try{
    chkTam.checked = localStorage.getItem('radarTamanho')==='1';
    if(localStorage.getItem('radarMinimo')) selMin.value = localStorage.getItem('radarMinimo');
  }catch(err){}
  function guardar(){try{localStorage.setItem('radarTamanho',chkTam.checked?'1':'0');localStorage.setItem('radarMinimo',selMin.value);}catch(err){} desenhar(); qtd=50; listar();}
  // ---- lista de lugares onde caiu granizo
  var qtd = 50, selOrdem = document.getElementById('ordem'), btnMais = document.getElementById('mais-relatos');
  function listar(){
    var caixa = document.getElementById('lista-relatos');
    var ini = (D.inicios||{})[abaAtual]||0, min = parseFloat(selMin.value)||1;
    var rs = ((D.estado&&D.estado.lsr&&D.estado.lsr.relatos)||[]).filter(function(r){return r[0]>=ini&&r[3]>=min;});
    if(!rs.length){caixa.innerHTML='<p class="vazio">Nenhum granizo relatado neste período</p>';btnMais.hidden=true;return;}
    rs.sort(selOrdem.value==='maior'?function(a,b){return b[3]-a[3]||b[0]-a[0];}:function(a,b){return b[0]-a[0]||b[3]-a[3];});
    var ver = rs.slice(0,qtd), h = '<div class="rolagem"><table><thead><tr><th>Data (Texas)</th><th>Local</th><th>Condado</th><th>Estado</th><th>Tamanho</th></tr></thead><tbody>';
    ver.forEach(function(r,i){
      h += '<tr data-i="'+i+'"><td>'+data(r[0])+'</td><td><b>'+txt(r[4]||'—')+'</b></td><td>'+txt(r[5])+'</td><td>'+txt(r[6])+'</td><td class="n"><span class="bola" style="background:'+cor(r[3])+'"></span>'+pol(r[3])+'</td></tr>';
    });
    caixa.innerHTML = h+'</tbody></table></div><p class="conta">Mostrando '+ver.length+' de '+rs.length+' lugares. Toque em uma linha para ver no mapa.</p>';
    btnMais.hidden = rs.length<=qtd;
    caixa.querySelectorAll('tbody tr').forEach(function(tr){tr.addEventListener('click',function(){
      var r = ver[+tr.dataset.i]; if(!mapa) return;
      mapa.setView([r[1],r[2]],9); document.getElementById('mapa').scrollIntoView({behavior:'smooth',block:'center'});
    });});
  }
  selOrdem.addEventListener('change',function(){qtd=50;listar();});
  btnMais.addEventListener('click',function(){qtd+=50;listar();});
  // ---- areas de previsao no mapa (hoje ou um dos proximos dias)
  var selPrev = document.getElementById('prev-mapa'), camadaPrev = null;
  (D.diasPrev||[]).forEach(function(d){var o=document.createElement('option');o.value=d.k;o.textContent=d.nome;o.dataset.tipo=d.tipo;selPrev.appendChild(o);});
  function desenharPrev(){
    if(!mapa) return;
    if(camadaPrev) camadaPrev.remove();
    var k = selPrev.value, est = D.estado||{};
    var gj = k==='d1' ? (est.spc&&est.spc.geojson) : (est.prev&&est.prev[k]&&est.prev[k].geojson);
    var oque = (selPrev.selectedOptions[0].dataset.tipo||'granizo')==='granizo' ? 'granizo' : 'tempo severo';
    var leg = document.getElementById('legenda-prev'), vistos = {}, h = '';
    if(!gj){leg.innerHTML='<span>Previsão indisponível para este dia</span>';return;}
    var fs = gj.features.filter(function(f){return f.geometry&&(f.geometry.type==='Polygon'||f.geometry.type==='MultiPolygon')&&!isNaN(parseFloat((f.properties||{}).LABEL));});
    camadaPrev = L.geoJSON({type:'FeatureCollection',features:fs},{style:function(f){var p=f.properties||{};return {color:p.stroke||'#b35c00',fillColor:p.fill||'#ffeb7f',fillOpacity:.35,weight:2.5};},
      onEachFeature:function(f,l){l.bindPopup('Chance de '+oque+': <b>'+Math.round(parseFloat(f.properties.LABEL)*100)+'%</b>');}}).addTo(mapa);
    camadaPrev.bringToBack();
    fs.map(function(f){return f.properties;}).sort(function(a,b){return parseFloat(a.LABEL)-parseFloat(b.LABEL);}).forEach(function(p){
      var v = Math.round(parseFloat(p.LABEL)*100); if(vistos[v]) return; vistos[v]=1;
      h += '<span><i class="quadro" style="border-color:'+txt(p.stroke||'#b35c00')+';background:'+txt(p.fill||'#ffeb7f')+'"></i>chance de '+oque+' '+v+'%</span> ';
    });
    leg.innerHTML = h || '<span>Sem área de risco marcada para este dia</span>';
  }
  selPrev.addEventListener('change',desenharPrev);
  chkTam.addEventListener('change',guardar); selMin.addEventListener('change',guardar);
  function aba(nome){
    abaAtual = nome;
    document.querySelectorAll('.abas button').forEach(function(b){b.setAttribute('aria-selected', b.dataset.aba===nome);});
    document.querySelectorAll('.painel').forEach(function(p){p.hidden = p.dataset.aba!==nome;});
    document.querySelectorAll('.painel h3.titulo').forEach(function(h){h.hidden = true;});
    desenhar(); qtd = 50; listar();
  }
  try{
    mapa = L.map('mapa',{preferCanvas:true,scrollWheelZoom:false}).setView([38,-96],4);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:12,attribution:'&copy; OpenStreetMap'}).addTo(mapa);
    mapa.on('moveend',function(){if(chkTam.checked) desenhar();});
    desenharPrev();
  }catch(err){
    document.getElementById('mapa').innerHTML='<p style="padding:20px;font-weight:700">Mapa indisponível agora. Os rankings abaixo continuam valendo.</p>';
    mapa = null;
  }
  document.querySelectorAll('.abas button').forEach(function(b){b.addEventListener('click',function(){aba(b.dataset.aba);});});
  aba('24h');
  var busca=document.getElementById('busca');
  function semAcento(s){return s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');}
  busca.addEventListener('input',function(){
    var q=semAcento(busca.value.trim()), n=0;
    document.querySelectorAll('#cartoes .cartao').forEach(function(c){
      var b=semAcento(c.dataset.busca), ok=!q||b.indexOf(q)>=0||(q.length===2&&b.split(' ').indexOf(q)>=0);
      c.hidden=!ok; if(ok)n++;
    });
    document.getElementById('sem-busca').hidden = n>0;
  });
})();
</script>
</body>
</html>
"""


def gerar_html(agora, rankings, estados, locais, spc, avisos, previsoes=None, historico=None):
    r24 = rankings["24h"]
    n24 = sum(l["relatos"] for l in r24) if r24 else 0
    maior24 = max([l["maior"] for l in r24] or [0])
    pmax = prob_maxima(spc)
    chance = "sem previsão" if pmax is None else ("menos de 5%" if pmax == 0 else "%d%%" % pmax)
    resumo = (
        '<div%s><b>%d</b><span>relatos de 1"+ em 24 h</span></div>'
        '<div><b>%s</b><span>maior pedra em 24 h</span></div>'
        '<div%s><b>%s</b><span>maior chance de granizo hoje</span></div>' % (
            ' class="forte"' if n24 else "", n24,
            e(fmt_pol(maior24)) if maior24 else "—",
            ' class="forte"' if (pmax or 0) >= 15 else "", e(chance)))
    botoes = "".join('<button role="tab" data-aba="%s" aria-selected="%s">%s</button>'
                     % (k, "true" if k == "24h" else "false", e(t)) for k, t in ABAS)
    paineis = "".join(
        '<section class="painel" data-aba="%s"><h3 class="titulo">%s</h3>%s</section>'
        % (k, e(t), html_ranking(rankings[k])) for k, t in ABAS)
    legenda = ""
    if spc is not None:
        vistos = []
        for f in spc.get("features", []):
            p = _prob(f)
            if p and p not in [v[0] for v in vistos]:
                pr = f.get("properties") or {}
                vistos.append((p, pr.get("stroke") or "#b35c00", pr.get("fill") or "#ffeb7f"))
        for p, borda, fundo in sorted(vistos):
            legenda += ('<span><i class="quadro" style="border-color:%s;background:%s"></i>'
                        'chance de granizo hoje %d%%</span>' % (e(borda), e(fundo), p))
        if not vistos:
            legenda = "<span>Sem área de previsão de granizo hoje (menos de 5%)</span>"
    blocos = {
        "__ATUALIZADO__": e(fmt_data(agora, True)),
        "__AVISOS__": "".join('<p class="aviso">⚠ %s</p>' % e(a) for a in avisos),
        "__RESUMO__": resumo, "__BOTOES__": botoes, "__PAINEIS__": paineis,
        "__LEGENDA_SPC__": legenda, "__ESTADOS__": html_estados(estados),
        "__PREVISOES__": html_previsoes(previsoes), "__HISTORICO__": html_historico(historico),
        "__CLIMA__": html_clima(locais, spc), "__RODAPE__": e(RODAPE),
        "__VERSAO__": agora.strftime("%Y%m%d%H%M"),
    }
    pagina = MODELO
    for chave, valor in blocos.items():
        pagina = pagina.replace(chave, valor)
    return pagina


# ---------------------------------------------------------------- notificacao

def _linha_rank(i, l):
    return "%d. %s, %s — %d relato%s, até %s" % (
        i, l["condado"], l["uf"], l["relatos"], "" if l["relatos"] == 1 else "s",
        fmt_pol(l["maior"]))


def montar_notificacao(rankings, spc, avisos, url):
    r24, r7 = rankings["24h"], rankings["7d"]
    pmax = prob_maxima(spc)
    linhas = ["ÚLTIMAS 24 HORAS"]
    linhas += [_linha_rank(i, l) for i, l in enumerate(r24[:5], 1)] or [SEM_GRANIZO]
    linhas += ["", "ÚLTIMOS 7 DIAS"]
    linhas += [_linha_rank(i, l) for i, l in enumerate(r7[:3], 1)] or [SEM_GRANIZO]
    linhas += ["", "CHANCE DE GRANIZO HOJE"]
    areas = areas_de_chance(spc)
    if spc is None:
        linhas.append("Previsão indisponível")
    elif not areas:
        linhas.append("Nenhuma área com 5% ou mais")
    for nivel, nomes in areas[:3]:
        extra = " e mais %d" % (len(nomes) - 6) if len(nomes) > 6 else ""
        linhas.append("%d%%: %s%s" % (nivel, ", ".join(nomes[:6]), extra))
    if avisos:
        linhas += [""] + ["⚠ " + a for a in avisos]
    if url:
        linhas += ["", url]
    n24 = sum(l["relatos"] for l in r24)
    titulo = ("Granizo EUA: %d relato%s de 1\"+ em 24 h" % (n24, "" if n24 == 1 else "s")
              if n24 else "Granizo EUA: sem relatos em 24 h")
    if pmax:
        titulo += " · chance hoje até %d%%" % pmax
    forte = bool(r24) or (pmax or 0) >= 15
    return {"title": titulo, "message": "\n".join(linhas)[:3800],
            "priority": 5 if forte else 3,
            "tags": ["rotating_light"] if forte else ["cloud"],
            "click": url or None}


def enviar_ntfy(msg):
    """Publica no ntfy. O topico vem so da variavel NTFY_TOPIC e nunca e impresso."""
    topico = (os.environ.get("NTFY_TOPIC") or "").strip()
    if not topico:
        print("NTFY_TOPIC nao definido: notificacao nao enviada.")
        return False
    corpo = {k: v for k, v in msg.items() if v}
    corpo["topic"] = topico
    req = urllib.request.Request(
        URL_NTFY, data=json.dumps(corpo).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": agente()})
    erro = None
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
            print("Notificacao enviada (prioridade %s)." % msg.get("priority"))
            return True
        except Exception as ex:
            erro = type(ex).__name__  # so o tipo: nada que possa mostrar o topico
            time.sleep(3 * (i + 1))
    raise RuntimeError("falha ao enviar a notificacao (%s)" % erro)


def url_pagina():
    return (os.environ.get("PAGINA_URL") or "").strip()


# ---------------------------------------------------------------- comandos

def gerar():
    agora = datetime.now(timezone.utc).replace(microsecond=0)
    estado = carregar_estado()
    avisos = []

    relatos, aviso = obter_lsr(estado, agora)
    if aviso:
        avisos.append(aviso)
    spc, aviso = obter_spc(estado, agora)
    if aviso:
        avisos.append(aviso)
    if spc is not None:
        venc = [(f.get("properties") or {}).get("EXPIRE_ISO") for f in spc.get("features", [])]
        venc = [v for v in venc if v]
        if venc and max(venc)[:16] < agora.strftime("%Y-%m-%dT%H:%M"):
            avisos.append("A previsão de granizo mostrada já venceu; a fonte ainda "
                          "não publicou a de hoje.")

    previsoes, aviso = obter_previsoes_futuras(estado, agora)
    if aviso:
        avisos.append(aviso)
    historico, aviso = obter_historico(estado, agora)
    if aviso:
        avisos.append(aviso)

    ini = periodos(agora)
    rankings = {k: ranking(relatos, ini[k], agora) for k, _ in ABAS}
    estados = ranking_estados(relatos, ini["ano"], agora)
    print("Relatos de 1\"+ no ano: %d | 24h: %d condados | 7d: %d condados"
          % (len(relatos), len(rankings["24h"]), len(rankings["7d"])))

    locais = montar_locais(rankings)
    aviso = obter_clima(locais, estado, agora)
    if aviso:
        avisos.append(aviso)

    os.makedirs(PASTA_DOCS, exist_ok=True)
    dados = {"gerado": iso(agora), "offsetTexas": offset_texas(agora),
             "inicios": {k: int(v.timestamp()) for k, v in ini.items()},
             "diasPrev": [{"k": p["chave"], "nome": nome_do_dia(p), "tipo": p["tipo"]}
                          for p in previsoes if p["geojson"] is not None],
             "estado": estado}
    with open(ARQ_DADOS, "w", encoding="utf-8", newline="\n") as f:
        f.write(PREFIXO_JS + json.dumps(dados, ensure_ascii=False, separators=(",", ":")) + ";")
    with open(ARQ_HTML, "w", encoding="utf-8", newline="\n") as f:
        f.write(gerar_html(agora, rankings, estados, locais, spc, avisos, previsoes, historico))
    os.makedirs(os.path.dirname(ARQ_NOTIF), exist_ok=True)
    with open(ARQ_NOTIF, "w", encoding="utf-8") as f:
        json.dump(montar_notificacao(rankings, spc, avisos, url_pagina()), f, ensure_ascii=False)
    print("Pagina gerada em docs/index.html (%d locais de clima, %d avisos)."
          % (len(locais), len(avisos)))


def notificar():
    with open(ARQ_NOTIF, encoding="utf-8") as f:
        msg = json.load(f)
    if not enviar_ntfy(msg) and os.environ.get("GITHUB_ACTIONS"):
        raise SystemExit("O segredo NTFY_TOPIC nao esta configurado no GitHub.")


def teste():
    ok = enviar_ntfy({
        "title": "Teste do Radar de Granizo EUA",
        "message": "Se você ouviu o apito forte, as notificações estão funcionando.",
        "priority": 5, "tags": ["white_check_mark"], "click": url_pagina() or None})
    if not ok:
        raise SystemExit(1)


def aviso_falha():
    link = ""
    if os.environ.get("GITHUB_RUN_ID"):
        link = "%s/%s/actions/runs/%s" % (
            os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
            os.environ.get("GITHUB_REPOSITORY", ""), os.environ["GITHUB_RUN_ID"])
    enviar_ntfy({
        "title": "Radar de Granizo EUA: a atualização falhou",
        "message": "O programa não conseguiu terminar a atualização de hoje. "
                   "A página continua com os dados anteriores.\n" + link,
        "priority": 4, "tags": ["warning"], "click": link or None})


def main(args):
    for saida in (sys.stdout, sys.stderr):
        try:
            saida.reconfigure(errors="replace")
        except Exception:
            pass
    if "--teste" in args:
        teste()
    elif "--aviso-falha" in args:
        aviso_falha()
    elif "--notificar" in args:
        notificar()
    elif "--gerar" in args:
        gerar()
    else:
        gerar()
        notificar()


if __name__ == "__main__":
    main(sys.argv[1:])
