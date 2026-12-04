import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import limpeza  # noqa: E402,F401  (pasta temporária apagada no fim da rodada)
import conexao  # noqa: E402
import fake_llama as fl  # noqa: E402
from fake_ollama import FakeOllama  # noqa: E402
from test_ultron import Gravador, TerminalFalso, c, console_de_teste, rodar  # noqa: E402

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 20).decode()


def pedido(nome, **argumentos):
    return {"function": {"name": nome, "arguments": argumentos}}


def config_llama(url, modelo=fl.MODELO):
    return dict(c.PADRAO, servidor=url, modelo=modelo)


def home_llama(url, modelo=fl.MODELO):
    """HOME de teste com o config.json apontando para o app Llama de mentira."""
    home = tempfile.mkdtemp(prefix="ultron-teste-")
    (Path(home) / ".ultron").mkdir()
    (Path(home) / ".ultron" / "config.json").write_text(json.dumps({"servidor": url, "modelo": modelo}),
                                                        encoding="utf-8")
    return home


class TestTraducao(unittest.TestCase):
    """Do formato do Ollama (o das conversas salvas) para o da OpenAI (o do app Llama)."""

    def test_imagem_do_usuario_vira_partes(self):
        saida = conexao.mensagens_para_openai([{"role": "user", "content": "que peça é essa?", "images": [PNG]}])
        self.assertEqual(saida, [{"role": "user", "content": [
            {"type": "text", "text": "que peça é essa?"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG}"}}]}])

    def test_tipo_da_imagem_pela_assinatura(self):
        self.assertTrue(conexao.url_da_imagem(JPEG).startswith("data:image/jpeg;base64,"))
        self.assertTrue(conexao.url_da_imagem("R0lGODlh").startswith("data:image/gif;"))
        self.assertTrue(conexao.url_da_imagem("UklGRiQA").startswith("data:image/webp;"))
        self.assertTrue(conexao.url_da_imagem("AAAA").startswith("data:image/jpeg;"))  # sem saber, jpeg

    def test_pedidos_e_resultados_ligados_pela_ordem(self):
        mensagens = [
            {"role": "system", "content": "Sou Ultron."},
            {"role": "user", "content": "veja a e b"},
            {"role": "assistant", "content": "", "tool_calls": [pedido("ler_arquivo", caminho="a.txt"),
                                                               pedido("ler_arquivo", caminho="b.txt")]},
            {"role": "tool", "tool_name": "ler_arquivo", "content": "A"},
            {"role": "tool", "tool_name": "ler_arquivo", "content": "B"},
            {"role": "assistant", "content": "Vou abrir.",
             "tool_calls": [dict(pedido("ver_imagem", caminho="c.png"), id="id-do-llama")]},
            {"role": "tool", "tool_name": "ver_imagem", "content": "imagem c.png", "images": [PNG]},
            {"role": "assistant", "content": "Pronto."},
        ]
        saida = conexao.mensagens_para_openai(mensagens)
        self.assertEqual(saida[2]["tool_calls"], [
            {"id": "chamada_1", "type": "function",
             "function": {"name": "ler_arquivo", "arguments": '{"caminho": "a.txt"}'}},
            {"id": "chamada_2", "type": "function",
             "function": {"name": "ler_arquivo", "arguments": '{"caminho": "b.txt"}'}}])
        self.assertEqual([(m["role"], m.get("tool_call_id")) for m in saida[3:5]],
                         [("tool", "chamada_1"), ("tool", "chamada_2")])
        self.assertEqual(saida[5]["tool_calls"][0]["id"], "id-do-llama")  # o id que veio do app fica
        self.assertEqual(saida[6]["tool_call_id"], "id-do-llama")
        self.assertEqual(saida[6]["content"][1]["image_url"]["url"], f"data:image/png;base64,{PNG}")
        self.assertEqual(saida[7], {"role": "assistant", "content": "Pronto."})
        self.assertNotIn("tool_name", json.dumps(saida))

    def test_corpo(self):
        ferramentas = [{"type": "function", "function": {"name": "x"}}]
        corpo = conexao.para_openai({"model": "m", "messages": [], "think": False, "tools": ferramentas})
        self.assertEqual(corpo, {"model": "m", "messages": [], "stream": True,
                                 "stream_options": {"include_usage": True},
                                 "chat_template_kwargs": {"enable_thinking": False}, "tools": ferramentas})
        self.assertNotIn("chat_template_kwargs", conexao.para_openai({"model": "m", "messages": []}))


class Calado(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass


class ServidorQualquer:
    """Um servidor que não é o Ollama nem o Llama (responde 501 a tudo)."""

    def __enter__(self):
        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Calado)
        self.url = f"http://127.0.0.1:{self.servidor.server_port}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.servidor.shutdown()
        self.servidor.server_close()


class TestDescobrir(unittest.TestCase):
    def test_ollama_e_llama(self):
        with FakeOllama() as ollama, fl.FakeLlama() as llama:
            self.assertEqual(conexao.tipo({"servidor": ollama.url}), conexao.OLLAMA)
            config = {"servidor": llama.url + "/"}
            self.assertEqual(conexao.tipo(config), conexao.LLAMA)
            self.assertEqual(conexao.tipo(config), conexao.LLAMA)
            self.assertEqual(llama.caminhos, ["/api/tags", "/v1/models"])  # perguntou uma vez só

    def test_nenhum_dos_dois(self):
        with ServidorQualquer() as outro:
            with self.assertRaises(conexao.ErroIA) as erro:
                conexao.tipo({"servidor": outro.url})
        self.assertIn("não respondeu como o Ollama nem como o app Llama", str(erro.exception))

    def test_fora_do_ar(self):
        with self.assertRaises(conexao.ErroIA) as erro:
            conexao.tipo({"servidor": "http://127.0.0.1:9"})
        self.assertTrue(str(erro.exception).startswith("Não consegui falar com o servidor dos modelos em "
                                                       "http://127.0.0.1:9."))
        self.assertEqual(conexao.fora_do_ar({"servidor": "http://127.0.0.1:9931"}),
                         "Não consegui falar com o app Llama. Abra o app Llama e tente de novo.")
        self.assertIn("ollama serve", conexao.fora_do_ar({"servidor": "http://localhost:11434"}))


class TestModelosDoLlama(unittest.TestCase):
    def setUp(self):
        self.fake = fl.FakeLlama().__enter__()
        self.config = {"servidor": self.fake.url}

    def tearDown(self):
        self.fake.__exit__()

    def test_listar(self):
        modelos = conexao.listar(self.config)
        self.assertEqual([m["nome"] for m in modelos], [fl.MODELO, fl.OUTRO, fl.ANTIGO, fl.QUEBRADO])  # sem o de voz
        self.assertEqual(modelos[0], {"nome": fl.MODELO, "carregado": False, "imagens": True, "contexto": 8192,
                                      "tamanho": 5_600_000_000, "parametros": None, "quantizacao": None})
        self.fake.carregados.add(fl.OUTRO)
        self.assertEqual([m["carregado"] for m in conexao.listar(self.config)], [False, True, False, False])

    def test_info_sem_carregar(self):
        # Fora da memória, o /props carregaria o modelo: ele não é pedido.
        nome, show = conexao.info_modelo(self.config, "teste")
        self.assertEqual(nome, fl.MODELO)
        self.assertEqual(show["capabilities"], ["completion", "vision", "tools", "thinking"])
        self.assertNotIn("/props", self.fake.caminhos)
        self.assertEqual(self.fake.carregados, set())

    def test_info_carregado(self):
        self.fake.carregados.update({fl.MODELO, fl.ANTIGO})
        self.assertEqual(conexao.info_modelo(self.config, fl.MODELO)[1]["capabilities"],
                         ["completion", "vision", "tools", "thinking"])
        self.assertEqual(conexao.info_modelo(self.config, fl.ANTIGO)[1]["capabilities"], ["completion"])

    def test_nome_que_nao_existe_ou_ambiguo(self):
        with self.assertRaises(conexao.ErroIA) as erro:
            conexao.info_modelo(self.config, "nao-existe")
        self.assertEqual(str(erro.exception),
                         f"O modelo 'nao-existe' não está no app Llama. Os modelos dele são: {fl.MODELO}, "
                         f'{fl.OUTRO}, {fl.ANTIGO}, {fl.QUEBRADO}. Use ultron -m NOME, ou troque o "modelo" '
                         f"em ~/.ultron/config.json.")
        with self.assertRaises(conexao.ErroIA) as erro:
            conexao.info_modelo(self.config, "q4_k_m")
        self.assertEqual(str(erro.exception),
                         f'Mais de um modelo tem "q4_k_m" no nome: {fl.MODELO}, {fl.QUEBRADO}. Diga qual.')
        with self.assertRaises(conexao.ErroIA):
            conexao.info_modelo(self.config, "whisper")  # o de voz não conta

    def test_carregar(self):
        conexao.carregar(self.config, fl.MODELO)
        self.assertEqual(self.fake.cargas, [fl.MODELO])
        self.assertIn(fl.MODELO, self.fake.carregados)
        conexao.carregar(self.config, fl.MODELO)  # já carregado: o "already running" não é erro
        self.assertEqual(self.fake.cargas, [fl.MODELO, fl.MODELO])

    def test_carregar_falha(self):
        with self.assertRaises(conexao.ErroIA) as erro:
            conexao.carregar(self.config, fl.QUEBRADO)
        self.assertTrue(str(erro.exception).startswith(f"O app Llama não conseguiu carregar o modelo {fl.QUEBRADO}."))

    def test_estado(self):
        self.assertIsNone(conexao.estado(self.config, fl.MODELO))
        self.fake.carregados.add(fl.MODELO)
        self.assertEqual(conexao.estado(self.config, fl.MODELO), {"size": 6_400_000_000, "context_length": 8192})
        self.assertEqual(c.resumo_modelo(fl.MODELO, {"capabilities": ["vision"], "details": {}},
                                         conexao.estado(self.config, fl.MODELO)),
                         [("modelo", f"{fl.MODELO} · lê imagens"),
                          ("memória", "6,4 GB · conversa até 8 mil tokens")])

    def test_descrever_e_listar_para_a_tela(self):
        modelos = conexao.listar(self.config)
        self.assertEqual(c.descrever_modelo(modelos[0]), "5,6 GB · lê imagens · conversa até 8 mil tokens")
        linhas = c.lista_de_modelos(modelos, fl.OUTRO).splitlines()
        self.assertTrue(linhas[1].startswith(f"● {fl.OUTRO}"))
        self.assertTrue(linhas[0].startswith(f"  {fl.MODELO}   5,6 GB"))


class TestConversaComLlama(unittest.TestCase):
    def setUp(self):
        self.fake = fl.FakeLlama().__enter__()
        self._conversas = c.CONVERSAS
        c.CONVERSAS = Path(tempfile.mkdtemp()) / "conversas"
        self.pasta = Path(tempfile.mkdtemp())
        self.conv = c.Conversa(config_llama(self.fake.url))
        self.conv.trocar_modelo(fl.MODELO)
        self.conv.base = self.pasta

    def tearDown(self):
        c.CONVERSAS = self._conversas
        self.fake.__exit__()

    def test_resposta_e_metricas(self):
        self.fake.respostas = ["Oi", ", humano."]
        g = Gravador()
        self.assertEqual(self.conv.perguntar("oi", exibidor=g), "Oi, humano.")
        self.assertEqual(g.chamadas, [("inicio",), ("texto", "Oi"), ("texto", ", humano."), ("fim", 64, 8192, None)])
        self.assertEqual(self.conv.metricas["eval_duration"], 3_200_000_000)
        self.assertEqual(self.conv.metricas["contexto_usado"], 412)
        self.assertEqual(c.linha_detalhes(self.conv.metricas, 8192, None).split("   ")[1:],
                         ["⚡ 20 tokens/s", "✎ 64 tokens", "▤ contexto 5%"])
        enviado = self.fake.pedidos[0]
        self.assertEqual(enviado["model"], fl.MODELO)
        self.assertEqual(enviado["chat_template_kwargs"], {"enable_thinking": False})
        self.assertTrue(enviado["stream"])
        self.assertEqual(enviado["messages"][-1], {"role": "user", "content": "oi"})
        self.assertIn("listar_pasta", [t["function"]["name"] for t in enviado["tools"]])

    def test_pensamento(self):
        self.conv.pensar = True
        self.fake.pensamentos = ["hmm, ", "12 vezes 12"]
        self.fake.respostas = ["144"]
        self.fake.atraso = 0.05
        g = Gravador()
        self.assertEqual(self.conv.perguntar("12*12?", exibidor=g), "144")
        self.assertIn(("pensando", "12 vezes 12"), g.chamadas)
        self.assertGreater(self.conv.pensou, 0.03)
        self.assertEqual(self.fake.pedidos[0]["chat_template_kwargs"], {"enable_thinking": True})

    def test_ferramentas_ida_e_volta(self):
        (self.pasta / "pedido.txt").write_text("4 velas NGK", encoding="utf-8")
        self.fake.rodadas = [{"tool_calls": [pedido("ler_arquivo", caminho="pedido.txt")]},
                             {"respostas": ["São 4 velas."]}]
        g = Gravador()
        self.assertEqual(self.conv.perguntar("o que diz o pedido?", exibidor=g), "São 4 velas.")
        self.assertIn(("acao", "lendo pedido.txt", False), g.chamadas)
        segunda = self.fake.pedidos[1]["messages"]
        self.assertEqual(segunda[-2], {"role": "assistant", "content": "", "tool_calls": [
            {"id": "id-0", "type": "function",
             "function": {"name": "ler_arquivo", "arguments": '{"caminho": "pedido.txt"}'}}]})
        self.assertEqual(segunda[-1]["role"], "tool")
        self.assertEqual(segunda[-1]["tool_call_id"], "id-0")
        self.assertIn("4 velas NGK", segunda[-1]["content"])
        # Na conversa salva, o pedido fica no formato do Ollama (argumentos num dicionário).
        self.assertEqual(self.conv.mensagens[2]["tool_calls"],
                         [{"function": {"name": "ler_arquivo", "arguments": {"caminho": "pedido.txt"}}, "id": "id-0"}])

    def test_imagem(self):
        foto = self.pasta / "peca.png"
        foto.write_bytes(base64.b64decode(PNG))
        self.conv.perguntar("que peça é essa?", imagens=[str(foto)], exibidor=Gravador())
        conteudo = self.fake.pedidos[0]["messages"][-1]["content"]
        self.assertEqual(conteudo[0], {"type": "text", "text": "que peça é essa?"})
        self.assertEqual(conteudo[1]["image_url"]["url"], f"data:image/png;base64,{PNG}")

    def test_conversa_grande_demais(self):
        self.fake.erro_de_contexto = True
        with self.assertRaises(c.ErroIA) as erro:
            self.conv.perguntar("oi", exibidor=Gravador())
        self.assertIn("/nova", str(erro.exception))
        self.assertEqual(len(self.conv.mensagens), 1)  # a pergunta saiu do histórico

    def test_linha_quebrada(self):
        self.fake.rodadas = [{"respostas": ["meio"], "quebrada": True}]
        with self.assertRaises(ValueError):
            self.conv.perguntar("oi", exibidor=Gravador())

    def test_recursos_conferidos_depois_de_carregar(self):
        self.conv.trocar_modelo("antigo")
        self.assertEqual(self.conv.modelo, fl.ANTIGO)
        self.assertTrue(self.conv.ferramentas)  # ainda não dá para saber
        c.carregar_modelo(self.conv.config, self.conv.modelo)
        self.conv.conferir_recursos()
        self.assertFalse(self.conv.ferramentas)
        self.assertEqual(self.conv.recursos, {"completion"})
        self.conv.perguntar("oi", exibidor=Gravador())
        self.assertNotIn("tools", self.fake.pedidos[0])
        self.assertNotIn("chat_template_kwargs", self.fake.pedidos[0])

    def test_lista_sem_terminal(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            c.comando(self.conv, "/modelo", [], console_de_teste(80))
        linhas = saida.getvalue().splitlines()
        self.assertEqual(linhas[0], f"Modelo: {fl.MODELO}")
        self.assertTrue(linhas[1].startswith(f"● {fl.MODELO}"))
        self.assertEqual(len(linhas), 6)  # o título, os 4 modelos e como trocar

    def test_trocar_por_um_pedaco_do_nome(self):
        with contextlib.redirect_stdout(io.StringIO()):
            c.comando(self.conv, "/modelo leve", [], console_de_teste(100))
        self.assertEqual(self.conv.modelo, fl.OUTRO)
        self.assertNotIn("vision", self.conv.recursos)

    def test_trocar_falha_ao_carregar(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            c.comando(self.conv, "/modelo grande", [], console_de_teste(100))
        self.assertEqual(self.conv.modelo, fl.MODELO)
        self.assertIn("não conseguiu carregar", saida.getvalue())
        self.assertIn(f"Continua com {fl.MODELO}.", saida.getvalue())


class TestLlamaNoPrograma(unittest.TestCase):
    def setUp(self):
        self.fake = fl.FakeLlama().__enter__()
        self.home = home_llama(self.fake.url)

    def tearDown(self):
        self.fake.__exit__()

    def test_lista_de_modelos(self):
        r = rodar(["--modelos"], self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        linhas = r.stdout.splitlines()
        self.assertEqual(linhas[0], "Modelos baixados no app Llama:")
        self.assertTrue(linhas[1].startswith(f"● {fl.MODELO}   5,6 GB · lê imagens"))
        self.assertEqual(len(linhas), 5)
        self.assertNotIn("Whisper", r.stdout)

    def test_pergunta_rapida(self):
        self.fake.respostas = ["Brasília", "."]
        r = rodar(["Capital do Brasil?"], self.home)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "Brasília.\n", ""))

    def test_outro_modelo_pelo_pedaco_do_nome(self):
        r = rodar(["-m", "leve", "oi"], self.home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.fake.pedidos[-1]["model"], fl.OUTRO)

    def test_modelo_que_nao_existe(self):
        r = rodar(["-m", "nao-existe", "oi"], self.home)
        self.assertEqual(r.returncode, 1)
        self.assertIn("O modelo 'nao-existe' não está no app Llama.", r.stderr)


class TestMenuDeModelos(unittest.TestCase):
    """O /modelo no terminal de verdade, com o app Llama."""

    def setUp(self):
        self.fake = fl.FakeLlama().__enter__()
        self.home = home_llama(self.fake.url)

    def tearDown(self):
        self.fake.__exit__()

    def teclas(self, t, *pedacos):
        for pedaco in pedacos:
            time.sleep(0.15)
            os.write(t.fd, pedaco)

    def test_trocar_e_desistir(self):
        t = TerminalFalso([], self.home)
        t.esperar("6,4 GB · conversa até 8 mil tokens")
        t.esperar("você ›")
        t.digitar("/modelo")
        t.esperar("Escolha o modelo")
        t.esperar(f"● {fl.MODELO}")
        self.teclas(t, b"\x1b[B", b"\r")  # desce para o segundo e troca
        t.esperar(f"modelo   {fl.OUTRO}")
        t.esperar("você ›")
        t.digitar("/modelo")
        t.esperar("Escolha o modelo")
        self.teclas(t, b"\x1b")
        t.esperar(f"Continua com {fl.OUTRO}.")
        t.esperar("você ›")
        self.assertEqual(t.encerrar(), 0)
        self.assertEqual(self.fake.cargas, [fl.MODELO, fl.OUTRO])
        config = json.loads((Path(self.home) / ".ultron" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["modelo"], fl.MODELO)  # o Enter troca só nesta conversa
        self.assertNotIn("Traceback", t.texto())

    def test_deixar_como_padrao(self):
        t = TerminalFalso([], self.home)
        t.esperar("você ›")
        t.digitar("/modelo")
        t.esperar("Escolha o modelo")
        self.teclas(t, b"\x1b[B", b"\x1b[B", b"p")  # o antigo, sem ferramentas
        t.esperar("ferramentas indisponíveis")
        t.esperar(f"O {fl.ANTIGO} agora é o modelo padrão do ultron.")
        t.esperar("você ›")
        self.assertEqual(t.encerrar(), 0)
        config = json.loads((Path(self.home) / ".ultron" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config, {"servidor": self.fake.url, "modelo": fl.ANTIGO})


if __name__ == "__main__":
    unittest.main()
