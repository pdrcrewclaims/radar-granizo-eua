# -*- coding: utf-8 -*-
"""Testes do Radar de Granizo EUA.  Rodar com:  python -m unittest -v test_radar"""
import unittest
from datetime import datetime, timedelta, timezone

import radar

UTC = timezone.utc
CAB = ("VALID,VALID2,LAT,LON,MAG,WFO,TYPECODE,TYPETEXT,CITY,COUNTY,STATE,"
       "SOURCE,REMARK,UGC,UGCNAME,QUALIFIER\n")


def linha(valid, lat, lon, mag, cidade, condado, uf):
    return "%s,x,%s,%s,%s,HGX,H,HAIL,%s,%s,%s,Public,obs,TXC000,%s,E\n" % (
        valid, lat, lon, mag, cidade, condado, uf, condado)


def rel(quando, mag, condado="Travis", uf="TX", cidade="Austin", lat=30.0, lon=-97.0):
    return {"t": int(quando.timestamp()), "lat": lat, "lon": lon, "mag": mag,
            "cidade": cidade, "condado": condado, "uf": uf}


class Falha:
    def __call__(self, *a, **k):
        raise RuntimeError("fonte fora do ar")


class TesteFiltroTamanho(unittest.TestCase):
    def test_so_conta_uma_polegada_ou_mais(self):
        csv = CAB + linha("202605011800", 30, -97, 0.75, "Austin", "Travis", "TX") \
                  + linha("202605011801", 30, -97, 1.0, "Austin", "Travis", "TX") \
                  + linha("202605011802", 30, -97, 2.5, "3 SE Austin", "Travis", "TX")
        todos = radar.parse_lsr_csv(csv)
        self.assertEqual(len(todos), 3)
        grandes = radar.filtrar_tamanho(todos)
        self.assertEqual([r["mag"] for r in grandes], [1.0, 2.5])


class TesteDuplicados(unittest.TestCase):
    def test_remove_relato_repetido_e_fica_o_maior(self):
        t = datetime(2026, 5, 1, 18, 0, tzinfo=UTC)
        rs = [rel(t, 1.0), rel(t, 1.75), rel(t, 1.0, lat=30.5),
              rel(t + timedelta(minutes=5), 1.0)]
        unicos = radar.remover_duplicados(rs)
        self.assertEqual(len(unicos), 3)
        self.assertIn(1.75, [r["mag"] for r in unicos])


class TestePeriodos(unittest.TestCase):
    def test_tres_periodos_no_fuso_do_texas(self):
        agora = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)
        p = radar.periodos(agora)
        self.assertEqual(p["24h"], datetime(2026, 12, 21, 13, 17, tzinfo=UTC))
        self.assertEqual(p["7d"], datetime(2026, 12, 15, 13, 17, tzinfo=UTC))
        self.assertEqual(p["30d"], datetime(2026, 11, 22, 13, 17, tzinfo=UTC))
        # 1o de janeiro 00:00 no Texas = 06:00 UTC
        self.assertEqual(p["ano"], datetime(2026, 1, 1, 6, 0, tzinfo=UTC))

    def test_virada_do_ano_segue_o_texas(self):
        # 1o jan 03:00 UTC ainda e 31 dez 21:00 no Texas
        agora = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)
        self.assertEqual(radar.inicio_do_ano_utc(agora), datetime(2026, 1, 1, 6, 0, tzinfo=UTC))

    def test_horario_de_verao_e_inverno(self):
        self.assertEqual(radar.offset_texas(datetime(2026, 1, 15, 12, tzinfo=UTC)), -6)
        self.assertEqual(radar.offset_texas(datetime(2026, 7, 15, 12, tzinfo=UTC)), -5)
        self.assertEqual(radar.offset_texas(datetime(2026, 3, 8, 7, 59, tzinfo=UTC)), -6)
        self.assertEqual(radar.offset_texas(datetime(2026, 3, 8, 8, 0, tzinfo=UTC)), -5)
        self.assertEqual(radar.offset_texas(datetime(2026, 11, 1, 7, 0, tzinfo=UTC)), -6)
        self.assertEqual(radar.fmt_data(datetime(2026, 12, 22, 13, 17, tzinfo=UTC), True),
                         "22/12/2026 07:17")

    def test_cada_relato_cai_no_periodo_certo(self):
        agora = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)
        rs = [rel(agora - timedelta(hours=2), 1.0, "A"),
              rel(agora - timedelta(days=3), 1.0, "B"),
              rel(agora - timedelta(days=60), 1.0, "C"),
              rel(datetime(2026, 1, 1, 5, 0, tzinfo=UTC), 1.0, "AnoPassado")]
        p = radar.periodos(agora)
        nomes = lambda k: sorted(l["condado"] for l in radar.ranking(rs, p[k], agora))
        self.assertEqual(nomes("24h"), ["A"])
        self.assertEqual(nomes("7d"), ["A", "B"])
        self.assertEqual(nomes("30d"), ["A", "B"])
        self.assertEqual(nomes("ano"), ["A", "B", "C"])


class TesteRanking(unittest.TestCase):
    def test_ordem_por_relatos_e_desempate_por_tamanho(self):
        t = datetime(2026, 5, 1, 18, 0, tzinfo=UTC)
        m = lambda n: t + timedelta(minutes=n)
        rs = [rel(m(1), 1.0, "Dois", cidade="2 N Alfa"), rel(m(2), 1.25, "Dois", cidade="Alfa"),
              rel(m(3), 4.0, "Um"),
              rel(m(4), 1.0, "DoisGrande"), rel(m(5), 3.0, "DoisGrande"),
              rel(m(6), 1.0, "Dois", uf="OK", cidade="Beta")]
        r = radar.ranking(rs, t, t + timedelta(hours=1))
        self.assertEqual([(l["condado"], l["uf"]) for l in r],
                         [("DoisGrande", "TX"), ("Dois", "TX"), ("Um", "TX"), ("Dois", "OK")])
        self.assertEqual(r[1]["cidade"], "Alfa")
        self.assertEqual(r[1]["relatos"], 2)
        self.assertEqual(r[0]["maior"], 3.0)
        self.assertEqual(r[0]["ultimo"], int(m(5).timestamp()))

    def test_limite_de_vinte(self):
        t = datetime(2026, 5, 1, 18, 0, tzinfo=UTC)
        rs = [rel(t, 1.0, "C%02d" % i) for i in range(30)]
        self.assertEqual(len(radar.ranking(rs, t, t)), 20)


class TesteDiaSemGranizo(unittest.TestCase):
    def test_pagina_e_notificacao_nunca_ficam_em_branco(self):
        agora = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)
        vazio = {k: [] for k, _ in radar.ABAS}
        spc = {"type": "FeatureCollection", "features": []}
        pagina = radar.gerar_html(agora, vazio, [], [], spc, [])
        self.assertGreaterEqual(pagina.count(radar.SEM_GRANIZO), 5)
        self.assertIn("22/12/2026 07:17", pagina)
        self.assertIn(radar.RODAPE, pagina)
        msg = radar.montar_notificacao(vazio, spc, [], "https://exemplo.test/")
        self.assertEqual(msg["priority"], 3)
        self.assertIn(radar.SEM_GRANIZO, msg["message"])

    def test_prioridade_cinco_com_granizo_ou_chance_de_15(self):
        t = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
        r = radar.ranking([rel(t, 1.0)], t, t)
        vazio = {k: [] for k, _ in radar.ABAS}
        sem = {"type": "FeatureCollection", "features": []}
        self.assertEqual(radar.montar_notificacao(dict(vazio, **{"24h": r}), sem, [], "")["priority"], 5)
        quadrado = [[[-98, 32], [-96, 32], [-96, 34], [-98, 34], [-98, 32]]]
        def spc(label):
            return {"type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {"LABEL": label},
                "geometry": {"type": "Polygon", "coordinates": quadrado}}]}
        self.assertEqual(radar.montar_notificacao(vazio, spc("0.15"), [], "")["priority"], 5)
        self.assertEqual(radar.montar_notificacao(vazio, spc("0.05"), [], "")["priority"], 3)
        self.assertEqual(radar.prob_granizo(spc("0.15"), 32.7767, -96.7970), 15)  # Dallas
        self.assertEqual(radar.prob_granizo(spc("0.15"), 29.7604, -95.3698), 0)   # Houston


class TesteFonteForaDoAr(unittest.TestCase):
    def test_relatos_mantem_ultimo_dado_bom_com_aviso(self):
        ontem = datetime(2026, 12, 21, 13, 17, tzinfo=UTC)
        agora = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)
        estado = {}
        bom = CAB + linha("202612211000", 30, -97, 2.0, "Austin", "Travis", "TX")
        relatos, aviso = radar.obter_lsr(estado, ontem, baixar=lambda a, b: bom)
        self.assertIsNone(aviso)
        self.assertEqual(len(relatos), 1)
        relatos, aviso = radar.obter_lsr(estado, agora, baixar=Falha())
        self.assertEqual(len(relatos), 1)
        self.assertEqual(relatos[0]["mag"], 2.0)
        self.assertIn("21/12/2026 07:17", aviso)
        self.assertEqual(estado["lsr"]["ok_em"], radar.iso(ontem))
        pagina = radar.gerar_html(agora, {k: [] for k, _ in radar.ABAS}, [], [], None, [aviso])
        self.assertIn('class="aviso"', pagina)

    def test_resposta_estranha_tambem_conta_como_falha(self):
        relatos, aviso = radar.obter_lsr({}, datetime(2026, 12, 22, tzinfo=UTC),
                                         baixar=lambda a, b: "<html>erro</html>")
        self.assertEqual(relatos, [])
        self.assertIn("fora do ar", aviso)

    def test_previsao_e_clima_mantem_ultimo_dado_bom(self):
        ontem = datetime(2026, 12, 21, 13, 17, tzinfo=UTC)
        agora = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)
        estado = {}
        gj, aviso = radar.obter_spc(estado, ontem,
                                    baixar=lambda: '{"type":"FeatureCollection","features":[]}')
        self.assertIsNone(aviso)
        gj, aviso = radar.obter_spc(estado, agora, baixar=Falha())
        self.assertEqual(gj["features"], [])
        self.assertIn("21/12/2026", aviso)

        class Bom:
            def previsao(self, lat, lon, hoje):
                return {"periodo": "Hoje", "temp": 70, "unidade": "F", "cond": "Ensolarado",
                        "chuva": 0, "vento": "S 5 mph"}

        class Ruim:
            def previsao(self, lat, lon, hoje):
                raise RuntimeError("503")

        loc = lambda: [{"nome": "Austin", "uf": "TX", "lat": 30.2672, "lon": -97.7431, "tipo": "cidade"}]
        a = loc()
        self.assertIsNone(radar.obter_clima(a, estado, ontem, cliente=Bom()))
        b = loc()
        aviso = radar.obter_clima(b, estado, agora, cliente=Ruim())
        self.assertIn("1 de 1", aviso)
        self.assertTrue(b[0]["clima"]["antigo"])
        self.assertEqual(b[0]["clima"]["temp"], 70)
        self.assertIn("Dado antigo, de 21/12/2026", radar.html_clima(b, gj))


class TestePrevisaoFutura(unittest.TestCase):
    AGORA = datetime(2026, 12, 22, 13, 17, tzinfo=UTC)

    @staticmethod
    def gj(valid, expire, label="0.15"):
        return ('{"type":"FeatureCollection","features":[{"type":"Feature","properties":'
                '{"LABEL":"%s","VALID_ISO":"%s","EXPIRE_ISO":"%s"},"geometry":{"type":"Polygon",'
                '"coordinates":[[[-98,32],[-96,32],[-96,34],[-98,34],[-98,32]]]}}]}'
                % (label, valid, expire))

    def test_dia_atual_vencido_e_fonte_fora_do_ar(self):
        bom = self.gj("2026-12-23T12:00:00+00:00", "2026-12-24T12:00:00+00:00")
        velho = self.gj("2026-12-05T12:00:00+00:00", "2026-12-06T12:00:00+00:00")
        estado = {}
        itens, aviso = radar.obter_previsoes_futuras(
            estado, self.AGORA, baixar=lambda url: bom if "day2" in url else velho)
        self.assertIsNone(aviso)
        self.assertEqual(len(itens), 7)
        self.assertEqual(itens[0]["dia"], "2026-12-23")
        self.assertEqual(radar.nome_do_dia(itens[0]), "Amanhã · qua 23/12")
        self.assertIsNone(itens[1]["geojson"])  # vencida: nao mostra como se fosse atual
        self.assertIn("não publicou", itens[1]["obs"])
        self.assertIn("Dallas TX", radar.html_previsoes(itens))
        # no dia seguinte a fonte cai: fica a ultima previsao boa, com aviso
        itens, aviso = radar.obter_previsoes_futuras(estado, self.AGORA, baixar=Falha())
        self.assertIn("7 de 7", aviso)
        self.assertIsNotNone(itens[0]["geojson"])
        self.assertIsNone(itens[1]["geojson"])

    def test_historico_do_proximo_mes(self):
        chamadas = []

        def baixar(ini, fim):
            chamadas.append((ini, fim))
            if ini.year in (2025, 2023):
                return CAB + linha(ini.strftime("%Y%m%d%H%M"), 30, -97, 2.0, "Austin", "Travis", "TX") \
                           + linha(ini.strftime("%Y%m%d%H%M"), 31, -97, 0.5, "Waco", "McLennan", "TX")
            return CAB

        estado = {}
        hist, aviso = radar.obter_historico(estado, self.AGORA, baixar=baixar)
        self.assertIsNone(aviso)
        self.assertEqual(len(chamadas), 5)
        self.assertEqual(chamadas[0], (datetime(2025, 12, 22, 13, 17, tzinfo=UTC),
                                       datetime(2026, 1, 21, 13, 17, tzinfo=UTC)))
        self.assertEqual((hist["de"], hist["ate"]), ("22/12", "21/01"))
        self.assertEqual(hist["estados"], [{"uf": "TX", "nome": "Texas", "relatos": 2,
                                            "anos": 2, "maior": 2.0}])
        self.assertEqual(hist["condados"][0]["condado"], "Travis")
        self.assertIn("2 de 5", radar.html_historico(hist))
        # dentro da mesma semana nao baixa de novo; depois, se a fonte cair, mantem o ultimo
        radar.obter_historico(estado, self.AGORA + timedelta(days=1), baixar=Falha())
        hist2, aviso = radar.obter_historico(estado, self.AGORA + timedelta(days=8), baixar=Falha())
        self.assertEqual(hist2["estados"][0]["relatos"], 2)
        self.assertIn("22/12/2026", aviso)
        self.assertIn("Histórico indisponível", radar.html_historico(None))


class TesteTraducao(unittest.TestCase):
    def test_condicoes(self):
        self.assertEqual(radar.traduzir_condicao("Mostly Sunny"), "Predomínio de sol")
        self.assertEqual(radar.traduzir_condicao("Chance Showers And Thunderstorms"),
                         "Chance de pancadas de chuva e trovoadas")
        self.assertEqual(radar.traduzir_condicao("Sunny then Rain Likely"),
                         "Ensolarado e depois chuva provável")
        self.assertEqual(radar.traduzir_condicao("Coisa Desconhecida"), "Coisa Desconhecida")


if __name__ == "__main__":
    unittest.main()
