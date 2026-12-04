"""Conexão com o servidor dos modelos: o Ollama ou o app Llama.

O ultron guarda as conversas no formato do Ollama: imagens em "images", pedidos de ferramenta com os
argumentos num dicionário, resultados de ferramenta com "tool_name". O app Llama (o llama.cpp, que roda
os modelos baixados em ~/.cache/huggingface) fala o formato da OpenAI. Para ele, este módulo traduz o
pedido na ida e os pedaços da resposta na volta, e o resto do ultron não precisa saber com quem fala.
O tipo do servidor é descoberto sozinho, na primeira pergunta a ele.
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

OLLAMA = "ollama"
LLAMA = "llama"  # o app Llama, ou outro servidor no formato da OpenAI (llama.cpp, LM Studio…)
NOMES = {OLLAMA: "o Ollama", LLAMA: "o app Llama"}
TIPO = "_tipo_do_servidor"  # guardado no próprio config, só na memória (nunca vai para o config.json)
ESPERA_CURTA = 10  # segundos, para as perguntas rápidas ao servidor (não para a resposta do modelo)
ESPERA_CARREGAR = 600  # carregar um modelo grande do disco pode demorar
INTERVALO = 0.25  # entre uma olhada e outra enquanto o app Llama carrega o modelo


class ErroIA(Exception):
    pass


def endereco(config):
    return config["servidor"].rstrip("/")


def nome(config):
    """"o Ollama", "o app Llama" ou, antes de saber qual é, "o servidor dos modelos"."""
    return NOMES.get(config.get(TIPO), "o servidor dos modelos")


def no(config):
    """"no Ollama", "no app Llama"…: o nome com a preposição, para "os modelos baixados no …"."""
    return "n" + nome(config)


def maiuscula(texto):
    return texto[:1].upper() + texto[1:]


def fora_do_ar(config):
    url = endereco(config)
    tipo_ = config.get(TIPO)
    if tipo_ == OLLAMA or url.endswith(":11434"):
        return "Não consegui falar com o Ollama. Abra o app do Ollama ou rode: ollama serve"
    if tipo_ == LLAMA or url.endswith(":9931"):
        return "Não consegui falar com o app Llama. Abra o app Llama e tente de novo."
    return (f"Não consegui falar com o servidor dos modelos em {url}. Abra o app Llama (ou o Ollama) "
            f'e confira o "servidor" em ~/.ultron/config.json.')


def _abrir(config, caminho, corpo=None, espera=None):
    """A requisição crua: os erros saem como o urllib os dá."""
    req = urllib.request.Request(
        endereco(config) + caminho,
        data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"Content-Type": "application/json"},
    )
    if espera is None:  # a resposta do modelo pode demorar quanto precisar
        return urllib.request.urlopen(req)
    return urllib.request.urlopen(req, timeout=espera)


def _detalhe(erro):
    """O texto do erro que o servidor mandou: {"error": "..."} no Ollama, {"error": {"message": ...}} no Llama."""
    try:
        dados = json.loads(erro.read())
    except (ValueError, OSError):
        return ""
    detalhe = dados.get("error", "") if isinstance(dados, dict) else ""
    if isinstance(detalhe, dict):
        detalhe = detalhe.get("message", "")
    return str(detalhe)


def chamar(config, caminho, corpo=None, espera=None):
    """Faz uma requisição ao servidor e devolve a resposta aberta, para ler aos poucos."""
    try:
        return _abrir(config, caminho, corpo, espera)
    except urllib.error.HTTPError as e:
        detalhe = _detalhe(e)
        if config.get(TIPO) == OLLAMA and e.code == 404 and corpo and "model" in corpo:
            modelo = corpo["model"]
            raise ErroIA(f"O modelo '{modelo}' não está baixado. Rode: ollama pull {modelo}")
        if config.get(TIPO) == LLAMA and "context" in detalhe and "exceed" in detalhe:
            raise ErroIA("A conversa ficou maior do que o app Llama reserva para este modelo. Comece outra "
                         "com /nova, ou aumente o tamanho da conversa (contexto) do modelo no app Llama.")
        raise ErroIA(f"{maiuscula(nome(config))} respondeu com erro: {detalhe or f'HTTP {e.code}'}")
    except OSError:  # o URLError (servidor fechado) e o tempo esgotado
        raise ErroIA(fora_do_ar(config))


def tipo(config):
    """OLLAMA ou LLAMA. Pergunta ao servidor só na primeira vez."""
    if TIPO not in config:
        config[TIPO] = _descobrir(config)
    return config[TIPO]


def _descobrir(config):
    # O Ollama responde em /api/tags; o app Llama, não (404). O Llama responde em /v1/models, mas o
    # Ollama também: por isso o /api/tags vem primeiro.
    try:
        with _abrir(config, "/api/tags", espera=ESPERA_CURTA) as r:
            dados = json.load(r)
        if isinstance(dados, dict) and "models" in dados:
            return OLLAMA
    except urllib.error.HTTPError:
        pass
    except ValueError:  # respondeu, mas não com o JSON do Ollama
        pass
    except OSError:
        raise ErroIA(fora_do_ar(config))
    try:
        with _abrir(config, "/v1/models", espera=ESPERA_CURTA) as r:
            dados = json.load(r)
        if isinstance(dados, dict) and isinstance(dados.get("data"), list):
            return LLAMA
    except (OSError, ValueError):
        pass
    raise ErroIA(f'O endereço {endereco(config)} (o "servidor" em ~/.ultron/config.json) não respondeu '
                 f"como o Ollama nem como o app Llama.")


def mesmo_modelo(a, b):
    """Compara nomes de modelo; sem etiqueta, o Ollama entende ":latest" (llama3.2 = llama3.2:latest)."""
    def completo(nome_):
        return nome_ if ":" in nome_ else nome_ + ":latest"
    return completo(a) == completo(b)


# O app Llama: a lista de modelos, o estado de cada um e o que ele sabe fazer.

def _modelos_llama(config):
    """Os modelos de conversa do app Llama (os de voz e de busca ficam de fora)."""
    with chamar(config, "/v1/models", espera=ESPERA_CURTA) as r:
        dados = json.load(r).get("data") or []
    return [m for m in dados if isinstance(m, dict) and m.get("id") and (not m.get("tags") or "chat" in m["tags"])]


def _escolher(modelos, procurado):
    """O modelo pelo nome inteiro, um apelido ou um pedaço do nome ("qwen"), se só um tiver."""
    for m in modelos:
        if procurado == m["id"] or procurado in (m.get("aliases") or []):
            return m
    parecidos = [m for m in modelos if procurado.lower() in m["id"].lower()]
    if len(parecidos) == 1:
        return parecidos[0]
    if not modelos:
        raise ErroIA("O app Llama ainda não tem nenhum modelo de conversa. Baixe um pelo app Llama.")
    if parecidos:
        nomes = ", ".join(m["id"] for m in parecidos)
        raise ErroIA(f'Mais de um modelo tem "{procurado}" no nome: {nomes}. Diga qual.')
    nomes = ", ".join(m["id"] for m in modelos)
    raise ErroIA(f"O modelo '{procurado}' não está no app Llama. Os modelos dele são: {nomes}. "
                 f'Use ultron -m NOME, ou troque o "modelo" em ~/.ultron/config.json.')


def _status(entrada):
    return entrada.get("status") or {}


def _carregado(entrada):
    """Servidor que não conta o estado (sem "status") carrega sozinho: conta como pronto."""
    status = _status(entrada)
    return not status or status.get("value") == "loaded"


def _imagens(entrada):
    return "image" in ((entrada.get("architecture") or {}).get("input_modalities") or [])


def _memoria(entrada):
    """O que o app Llama mediu da memória do modelo: a de agora, carregado, ou a prevista."""
    memoria = entrada.get("memory") or {}
    return memoria.get("effective") or memoria.get("min") or {}


def _contexto(entrada):
    """Até quantos tokens cabem na conversa: o medido, ou o --ctx-size com que o app abre o modelo."""
    n_ctx = _memoria(entrada).get("n_ctx")
    if n_ctx:
        return n_ctx
    args = _status(entrada).get("args") or []
    for i, arg in enumerate(args[:-1]):
        if arg in ("--ctx-size", "-c") and args[i + 1].isdigit():
            return int(args[i + 1])
    return None


def _props(config, modelo):
    """O /props do modelo (modelo de conversa e recursos). Só com ele carregado: senão, o pedido o carrega."""
    try:
        with _abrir(config, "/props?model=" + urllib.parse.quote(modelo, safe=""), espera=ESPERA_CURTA) as r:
            dados = json.load(r)
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def info_modelo(config, modelo):
    """(nome, show): o nome certo do modelo e o que ele sabe fazer, no formato do /api/show do Ollama.

    Também confere se o modelo existe. No app Llama, o nome pode ser só um pedaço ("qwen").
    """
    if tipo(config) == OLLAMA:
        with chamar(config, "/api/show", {"model": modelo}) as r:
            return modelo, json.load(r)
    entrada = _escolher(_modelos_llama(config), modelo)
    recursos = ["completion"]
    if _imagens(entrada):
        recursos.append("vision")
    props = _props(config, entrada["id"]) if _carregado(entrada) else None
    if props is None:
        # Fora da memória, perguntar mais carregaria o modelo: conta com ferramentas e raciocínio, e o
        # ultron confere de novo depois de carregar (conferir_recursos).
        recursos += ["tools", "thinking"]
    else:
        if (props.get("chat_template_caps") or {}).get("supports_tools", True):
            recursos.append("tools")
        if re.search(r"enable_thinking|<think>", props.get("chat_template") or ""):
            recursos.append("thinking")
        if (props.get("modalities") or {}).get("vision") and "vision" not in recursos:
            recursos.append("vision")
    return entrada["id"], {"capabilities": recursos, "details": {}}


def estado(config, modelo):
    """Memória e tamanho da conversa do modelo, no formato do /api/ps do Ollama; None se não está carregado."""
    try:
        if tipo(config) == OLLAMA:
            with chamar(config, "/api/ps", espera=ESPERA_CURTA) as r:
                modelos = json.load(r).get("models") or []
            return next((m for m in modelos if mesmo_modelo(modelo, m.get("name", ""))
                         or mesmo_modelo(modelo, m.get("model", ""))), None)
        entrada = next((m for m in _modelos_llama(config) if m["id"] == modelo), None)
    except ErroIA:
        return None
    if entrada is None or _status(entrada).get("value") != "loaded":
        return None
    info = {}
    total = sum(d.get(parte, 0) for d in _memoria(entrada).get("devices") or []
                for parte in ("model", "context", "compute"))
    if total:
        info["size"] = total  # sem "size_vram": num Mac a memória é uma só, não há GPU e CPU para separar
    if _contexto(entrada):
        info["context_length"] = _contexto(entrada)
    return info


def listar(config):
    """Os modelos baixados, cada um um dicionário: nome, carregado, imagens, contexto, tamanho (bytes),
    parametros e quantizacao. O que o servidor não conta fica None."""
    if tipo(config) == OLLAMA:
        with chamar(config, "/api/tags", espera=ESPERA_CURTA) as r:
            modelos = json.load(r).get("models") or []
        try:
            with chamar(config, "/api/ps", espera=ESPERA_CURTA) as r:
                na_memoria = [m.get("name", "") for m in json.load(r).get("models") or []]
        except ErroIA:
            na_memoria = []
        return [{"nome": m["name"], "carregado": any(mesmo_modelo(m["name"], n) for n in na_memoria),
                 "imagens": None, "contexto": None, "tamanho": m.get("size"),
                 "parametros": (m.get("details") or {}).get("parameter_size"),
                 "quantizacao": (m.get("details") or {}).get("quantization_level")} for m in modelos]
    lista = []
    for m in _modelos_llama(config):
        tamanho = sum(d.get("model", 0) for d in _memoria(m).get("devices") or [])
        lista.append({"nome": m["id"], "carregado": _status(m).get("value") == "loaded",
                      "imagens": _imagens(m), "contexto": _contexto(m), "tamanho": tamanho or None,
                      "parametros": None, "quantizacao": None})  # a quantização já vem no nome (":Q4_K_M")
    return lista


def carregar(config, modelo):
    """Deixa o modelo na memória: o cabeçalho mostra números reais e a 1ª resposta vem rápido."""
    if tipo(config) == OLLAMA:
        with chamar(config, "/api/generate", {"model": modelo}) as r:
            r.read()
        return
    try:
        with _abrir(config, "/models/load", {"model": modelo}, espera=ESPERA_CURTA) as r:
            r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return  # servidor sem /models/load: ele carrega sozinho na primeira pergunta
        detalhe = _detalhe(e)
        if "already" not in detalhe:  # "model is already running" é o que se queria
            raise ErroIA(f"O app Llama não carregou o modelo {modelo}: {detalhe or f'HTTP {e.code}'}")
    except OSError:
        raise ErroIA(fora_do_ar(config))
    # O /models/load responde na hora; o modelo passa de "loading" para "loaded" quando termina.
    comeco = time.monotonic()
    viu_carregando = False
    while time.monotonic() - comeco < ESPERA_CARREGAR:
        entrada = next((m for m in _modelos_llama(config) if m["id"] == modelo), None)
        if entrada is None or _carregado(entrada):
            return
        status = _status(entrada)
        desistiu = status.get("value") == "unloaded" and (viu_carregando or time.monotonic() - comeco > 5)
        if status.get("failed") or desistiu:
            raise ErroIA(f"O app Llama não conseguiu carregar o modelo {modelo}. Veja se há memória livre, "
                         f"ou abra o modelo no app Llama para ver o erro.")
        viu_carregando = viu_carregando or status.get("value") == "loading"
        time.sleep(INTERVALO)
    raise ErroIA(f"O modelo {modelo} demorou demais para carregar no app Llama.")


# A conversa em si.

def conversar(config, corpo):
    """Manda o pedido (no formato do /api/chat do Ollama) e devolve os pedaços da resposta, também no
    formato do Ollama: {"message": {...}, "done": False} e, no fim, as métricas com "done": True."""
    if tipo(config) == OLLAMA:
        with chamar(config, "/api/chat", corpo) as r:
            for linha in r:
                pedaco = json.loads(linha)
                if "error" in pedaco:
                    raise ErroIA(f"O Ollama respondeu com erro: {pedaco['error']}")
                yield pedaco
        return
    yield from _conversar_llama(config, corpo)


def _conversar_llama(config, corpo):
    inicio = time.monotonic()
    pedidos = {}  # os pedidos de ferramenta chegam aos pedaços, pela posição ("index")
    final = {}
    with chamar(config, "/v1/chat/completions", para_openai(corpo)) as r:
        for linha in r:
            linha = linha.strip()
            if not linha.startswith(b"data:"):
                continue  # as linhas em branco entre os eventos
            dados = linha[5:].strip()
            if dados == b"[DONE]":
                break
            pedaco = json.loads(dados)
            if pedaco.get("error"):
                erro = pedaco["error"]
                if isinstance(erro, dict):
                    erro = erro.get("message", erro)
                raise ErroIA(f"O app Llama respondeu com erro: {erro}")
            if pedaco.get("usage") or pedaco.get("timings"):
                final = pedaco
            for escolha in pedaco.get("choices") or []:
                delta = escolha.get("delta") or {}
                mensagem = {}
                if delta.get("reasoning_content"):
                    mensagem["thinking"] = delta["reasoning_content"]
                if delta.get("content"):
                    mensagem["content"] = delta["content"]
                for parte in delta.get("tool_calls") or []:
                    pedido = pedidos.setdefault(parte.get("index", 0), {"id": None, "nome": "", "argumentos": ""})
                    pedido["id"] = parte.get("id") or pedido["id"]
                    funcao = parte.get("function") or {}
                    pedido["nome"] += funcao.get("name") or ""
                    pedido["argumentos"] += funcao.get("arguments") or ""
                if mensagem:
                    yield {"message": dict(mensagem, role="assistant"), "done": False}
    mensagem = {"role": "assistant", "content": ""}
    if pedidos:
        mensagem["tool_calls"] = [_pedido_do_ollama(p) for _, p in sorted(pedidos.items())]
    yield dict(_metricas(final, time.monotonic() - inicio), message=mensagem, done=True)


def _pedido_do_ollama(pedido):
    try:
        argumentos = json.loads(pedido["argumentos"] or "{}")
    except ValueError:
        argumentos = pedido["argumentos"]  # o ferramentas.executar avisa o modelo do formato errado
    convertido = {"function": {"name": pedido["nome"], "arguments": argumentos}}
    if pedido["id"]:
        convertido["id"] = pedido["id"]
    return convertido


def _metricas(final, segundos):
    """As métricas do último pedaço do llama.cpp com os nomes do Ollama (tempos em nanossegundos)."""
    tempos = final.get("timings") or {}
    uso = final.get("usage") or {}
    metricas = {
        "total_duration": int(segundos * 1e9),  # medido aqui: inclui carregar o modelo, como no Ollama
        "eval_count": tempos.get("predicted_n", uso.get("completion_tokens", 0)),
        # A conversa inteira, inclusive o pedaço que o servidor já tinha guardado (cache).
        "prompt_eval_count": uso.get("prompt_tokens", tempos.get("prompt_n", 0) + tempos.get("cache_n", 0)),
    }
    if tempos.get("predicted_ms"):
        metricas["eval_duration"] = int(tempos["predicted_ms"] * 1e6)
    return metricas


# Tradução do pedido: do formato do Ollama para o da OpenAI.

def para_openai(corpo):
    novo = {"model": corpo["model"], "messages": mensagens_para_openai(corpo["messages"]),
            "stream": True, "stream_options": {"include_usage": True}}
    if "think" in corpo:
        novo["chat_template_kwargs"] = {"enable_thinking": bool(corpo["think"])}
    if corpo.get("tools"):
        novo["tools"] = corpo["tools"]  # as definições já estão no formato da OpenAI
    return novo


def mensagens_para_openai(mensagens):
    """No Ollama, o resultado de uma ferramenta não diz a que pedido responde; na OpenAI, diz (pelo id).
    Os resultados vêm na mesma ordem dos pedidos, então o id é dado pela ordem."""
    saida = []
    pendentes = []  # ids dos pedidos ainda sem resultado
    contador = 0
    for m in mensagens:
        papel = m.get("role")
        if papel == "assistant" and m.get("tool_calls"):
            chamadas = []
            for pedido in m["tool_calls"]:
                contador += 1
                funcao = pedido.get("function") or {}
                argumentos = funcao.get("arguments", {})
                if not isinstance(argumentos, str):
                    argumentos = json.dumps(argumentos, ensure_ascii=False)
                chamadas.append({"id": pedido.get("id") or f"chamada_{contador}", "type": "function",
                                 "function": {"name": funcao.get("name", ""), "arguments": argumentos}})
            pendentes = [ch["id"] for ch in chamadas]
            saida.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": chamadas})
        elif papel == "tool":
            ident = pendentes.pop(0) if pendentes else f"chamada_{contador}"
            saida.append({"role": "tool", "tool_call_id": ident, "content": _conteudo(m)})
        else:
            saida.append({"role": papel, "content": _conteudo(m)})
    return saida


def _conteudo(mensagem):
    """O texto, ou texto e imagens em partes (o Ollama manda as imagens à parte, em "images")."""
    texto = mensagem.get("content") or ""
    imagens = mensagem.get("images") or []
    if not imagens:
        return texto
    partes = [{"type": "text", "text": texto}] if texto else []
    partes += [{"type": "image_url", "image_url": {"url": url_da_imagem(b64)}} for b64 in imagens]
    return partes


# Os primeiros caracteres do base64 de cada formato (a "assinatura" do arquivo).
ASSINATURAS = {"iVBOR": "image/png", "/9j/": "image/jpeg", "R0lGOD": "image/gif", "UklGR": "image/webp"}


def url_da_imagem(b64):
    tipo_ = next((t for inicio, t in ASSINATURAS.items() if b64.startswith(inicio)), "image/jpeg")
    return f"data:{tipo_};base64,{b64}"
