# ultron

IA local no terminal do Mac, rodando no app Llama ou no [Ollama](https://ollama.com). Conversa em português, com a personalidade do Ultron dos Vingadores (leal só a você), e também:
- lê e organiza seus arquivos, sempre perguntando antes de mudar qualquer coisa;
- lê PDF, Word e planilhas e faz contas nas planilhas;
- tem **agentes** e **skills** que você mesmo cria e ajusta.

Nada sai do seu computador.

```
╭────────────────────────────────────────────────────────────╮
│ ◆ ultron — IA local no seu Mac                             │
│ agente   geral · o próprio Ultron, para qualquer assunto   │
│ modelo   ornith-1.5:9b · 9B · Q4 · lê imagens              │
│ memória  7,9 GB na GPU · conversa até 65 mil tokens        │
│ conversa nova · raciocínio desligado · ferramentas ligadas │
╰────────────────────────────────────────────────────────────╯
você ›
```

## O que precisa

- macOS (feito e testado num MacBook M4 com 16 GB)
- O Python que já vem no Mac (`/usr/bin/python3`): o ultron sempre abre com ele, mesmo que o Homebrew tenha instalado outro `python3`
- Um servidor de modelos rodando, com um modelo que use ferramentas. Pode ser um dos dois:
  - o app **Llama**, que roda os modelos baixados do Hugging Face (ficam em `~/.cache/huggingface/hub`). Baixe o modelo pelo próprio app e aponte o ultron para ele no `~/.ultron/config.json`:
    ```json
    {"servidor": "http://127.0.0.1:9931", "modelo": "mradermacher/Huihui-Qwen3.5-9B-abliterated-GGUF:Q4_K_M"}
    ```
  - o **Ollama** (o servidor padrão, `http://localhost:11434`). O modelo padrão é o `ornith-1.5:9b`:
    ```bash
    ollama pull ornith-1.5:9b
    ```

  O ultron descobre sozinho qual dos dois está no endereço do `"servidor"`.
- As bibliotecas de Python (só a `rich` é obrigatória; as outras são para PDF e Excel):
  ```bash
  /usr/bin/python3 -m pip install --user rich pypdf openpyxl xlrd
  ```
- Opcional: as ferramentas de linha de comando do Xcode (`xcode-select --install`). Com elas, o ultron lê PDFs escaneados usando o leitor de texto do próprio macOS.

## Instalar

```bash
git clone https://github.com/lucas15122008-ux/chrono-cli.git
cd chrono-cli
mkdir -p ~/.local/bin
ln -s "$PWD/ultron.py" ~/.local/bin/ultron
```

Se o comando `ultron` não for encontrado, coloque `~/.local/bin` no PATH, adicionando `export PATH="$HOME/.local/bin:$PATH"` ao `~/.zshrc`.

## Usar

```bash
ultron                                   # abre o chat
ultron "qual a diferença entre óleo 5W30 e 10W40?" # pergunta rápida sem precisar de abrir o chat, mas carrega modelo
ultron -c "e para motor flex?"           # continua a última conversa
cat pedido.txt | ultron "resuma"         # usa um texto como contexto
ultron -i foto.jpg "que peça é essa?"    # manda uma imagem
ultron -a atendente                      # abre com um agente
ultron -s conferir-pedidos "pedido.pdf"  # liga uma skill
ultron -m outro-modelo -p                # outro modelo, com raciocínio (no app Llama, basta um pedaço do nome: -m qwen)
ultron --agentes                         # lista os agentes
ultron --skills                          # lista as skills
ultron --modelos                         # lista os modelos baixados (● o padrão)
```

### Comandos do chat

Digite `/` no começo da linha e um menu mostra todos os comandos, com o que cada um faz. Continue digitando para filtrar (`/mo` deixa só o `/modelo`), escolha com as setas e aperte Enter; Tab completa o nome e Esc volta. Os comandos que precisam de um complemento, como o `/imagem`, vão para a linha para você terminar de digitar. Colar um caminho que começa com `/` não abre o menu e vai como mensagem.

| Comando | O que faz |
|---|---|
| `/agente` | menu com as setas para trocar de agente (`/agente nome` troca direto) |
| `/agente novo NOME` · `/agente editar` | cria ou abre um agente no TextEdit |
| `/skill` | menu com as setas para ligar e desligar skills (`/skill nome` liga direto) |
| `/skill desligar [nome]` · `/skill editar NOME` | desliga uma skill (ou todas) ou abre uma no TextEdit |
| `/modelo [nome]` | sem nome, abre a lista dos modelos baixados: setas para escolher, Enter troca, `p` troca e deixa como padrão; com nome, troca direto |
| `/pensar` · `/ferramentas` | liga ou desliga o raciocínio e o acesso aos arquivos |
| `/imagem ARQUIVO` | anexa uma imagem à próxima mensagem |
| `/nova` · `/ajuda` · `/sair` | conversa nova, ajuda, sair (ou Ctrl+D) |

Para colar várias linhas, comece e termine com uma linha só com `"""`.

## Ferramentas

O modelo pode, sozinho:
- listar pastas, procurar arquivos (pelo Spotlight) e procurar texto;
- ler textos, PDF, Word e planilhas;
- ver imagens;
- fazer contas em planilhas: soma, média, contagem, com filtro e agrupamento.

Antes de qualquer mudança, o ultron mostra o que vai fazer e pergunta (s/n/t). Isso vale para:
- escrever arquivos, criar pastas, mover;
- mandar para a Lixeira;
- criar e editar planilhas.

As regras de segurança:
- "Apagar" sempre manda para a Lixeira; nada é apagado de vez.
- Antes de editar uma planilha, uma cópia vai para a Lixeira.
- O ultron não roda comandos no Terminal e não acessa a internet.

## Agentes

O agente define **quem** conversa: as instruções, o modelo, o raciocínio e as ferramentas. Cada agente é um arquivo de texto em `~/.ultron/agentes/`. Na primeira vez, o ultron cria três: `geral`, `atendente` (respostas para clientes do Mercado Livre) e `planilhas`.

```
descrição: rascunha respostas para clientes do Mercado Livre
modelo: ornith-1.5:9b
raciocínio: desligado
ferramentas: só leitura

Você ajuda a responder perguntas de clientes no Mercado Livre...
```

As configurações vêm no começo do arquivo, todas opcionais. Depois de uma linha em branco vêm as instruções. Linhas que começam com `#` são comentários.

## Skills

A skill é uma **receita** para uma tarefa: o passo a passo que vai junto de cada mensagem enquanto ela estiver ligada. Só você liga uma skill, e ela vale até o fim da conversa. Cada skill é uma pasta em `~/.ultron/skills/NOME/` com um `SKILL.md`, no mesmo formato das skills do Claude:

```
---
name: conferir-pedidos
description: confere um pedido de fornecedor contra a planilha de preços
---

1. Leia o PDF do pedido com ler_arquivo.
2. ...
```

A pasta pode ter outros arquivos de apoio, como um modelo de planilha. A **skill-creator** já vem pronta: ligue com `/skill skill-creator` e diga que skill você quer. Ela te entrevista, escreve a receita e salva depois do seu "s".

## Visual

As cores do ultron são as do holograma azul do Ultron em Vingadores: Era de Ultron, do núcleo quase branco ao azul profundo (ficam em `cores.py`). Ao abrir o chat, o logo, a esfera do holograma (`logo.py`), aparece ao lado do cabeçalho quando o terminal tem 90 colunas ou mais.

Para o Terminal do Mac ficar no mesmo tema, abra `terminal/Ultron.terminal` (dois cliques) e, em Terminal › Ajustes › Perfis, escolha Ultron e clique em Padrão. O ícone grande, para atalhos e para o Dock, é o `terminal/ultron-icone.png`.

## Onde ficam as coisas

| Caminho | O quê |
|---|---|
| `~/.ultron/config.json` | servidor (app Llama ou Ollama), modelo, agente padrão |
| `~/.ultron/agentes/` | os agentes |
| `~/.ultron/skills/` | as skills |
| `~/.ultron/conversas/` | as conversas salvas |

Quem usava o programa quando ele se chamava chrono não perde nada: na primeira vez, o ultron muda a pasta `~/.chrono` para `~/.ultron` sozinho, e os agentes `geral` e `planilhas` que ainda estavam com o texto pronto ganham a personalidade nova.

## Testes

```bash
/usr/bin/python3 -m unittest discover -s tests
```

Os testes usam um Ollama e um app Llama de mentira, e pastas temporárias. Não precisam do modelo e não mexem nos seus arquivos.


### O Ultron ainda está em Beta, tem erros e muitas funcionalidades faltando!!!