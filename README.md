# Jarvis Holograma — controle por gestos

![licença](https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-blue)

> **Status: em desenvolvimento.** O rastreamento de mão e os gestos já
> funcionam, mas o holograma e a interface ainda estão sendo construídos e
> mudam com frequência. Ainda não é uma versão estável.

Módulo de **rastreamento de mão + holograma** de um assistente pessoal
inspirado no JARVIS (Homem de Ferro). A webcam captura a mão (MediaPipe),
os gestos viram eventos e o holograma reage a eles.

## Onde isso se encaixa

Este módulo é um dos "braços" de um assistente maior, construído a partir
do **OpenJarvis**. Os braços previstos:

| Braço | Papel |
|---|---|
| **Holograma (este repo)** | Gestos e visual: mão controla o holograma (em desenvolvimento) |
| **Obsidian** | Memória e notas do assistente (o vault) |
| **secondbrain3d** | Segundo cérebro em 3D, integrado ao assistente |
| **OpenJarvis** | Base/orquestração do assistente |

Obsidian e secondbrain3d ainda serão integrados; hoje só o módulo de
gestos está neste repositório.

### SecondBrain3D (braço do Obsidian)

Repositório próprio: [SecondBrain3d](https://github.com/Reinaldo-rNeto/SecondBrain3d).
Transforma cada nota do vault do Obsidian em uma estrela, agrupadas por área.

| Galáxia | Visão geral |
|---|---|
| ![Galáxia do SecondBrain3D](docs/img/secondbrain3d-galaxia.png) | ![Visão geral do SecondBrain3D](docs/img/secondbrain3d-home.png) |

## Créditos e licença

- Código deste repositório: **Apache License 2.0** (ver `LICENSE` e `NOTICE`).
- Usa [MediaPipe](https://github.com/google-ai-edge/mediapipe) para o rastreamento.
- Ideia inspirada no [Retrolens](https://github.com/syahdanfx/Retrolens).
- Base do assistente: OpenJarvis (open-jarvis, Stanford). Referência de
  voz e trava de permissão: OpenUltron (codeWithNitish01), derivado do
  OpenJarvis sob Apache 2.0.

---

> O restante deste arquivo é o **diário técnico** do módulo de gestos
> (decisões, testes e achados), escrito durante o desenvolvimento.

# Holograma — hand tracking -> TouchDesigner

Rastreamento de mão via webcam (MediaPipe) mandando valores por OSC pro
patch do TouchDesigner (`Documents/jarvis/NewProject.20.toe`, rede
`/project1/geo1`). Inspirado no [Retrolens](https://github.com/syahdanfx/Retrolens),
só que em vez de desenhar filtro na imagem, os gestos viram controles do
holograma (a esfera `sphere1 -> transform1 -> null1`).

## Rodando

```bash
cd holograma
pip install -r requirements.txt
python hand_osc.py
```

Abre uma janelinha de preview com o esqueleto da mão desenhado (`--no-preview`
pra rodar sem ela, mais leve). Deixa essa janela em segundo plano rodando
enquanto o TouchDesigner está aberto — os dois processos são independentes,
falam só por OSC em `127.0.0.1:9001`.

Na primeira execução ele baixa sozinho um arquivo de modelo (`hand_landmarker.task`,
alguns MB) e guarda em `holograma/models/` — precisa de internet só nessa
primeira vez.

> **Nota:** o `mediapipe.solutions.hands` (API antiga) foi removido do pacote
> a partir da versão 0.10.31, e não existe wheel de `mediapipe` pra Python
> novo (3.13+) numa versão anterior a essa. Por isso o script usa a API nova,
> "MediaPipe Tasks" (`mp.tasks.vision.HandLandmarker`) — funciona igual pro
> que a gente precisa, só a forma de chamar que mudou.

## Do lado do TouchDesigner

Precisa de um **OSC In CHOP** em `/project1/geo1` (ou em qualquer rede,
contanto que o `transform1` consiga referenciar ele), configurado com:

- Network Port: `9001`
- Address: deixa em branco / aceita tudo (o CHOP já separa cada
  `/hand/...` num canal)

Os canais que chegam (nomes batem com o final do endereço OSC):
`present`, `x`, `y`, `scale`, `pinch`, `fist`, e (com 2 mãos) `count`, `spread`.

## Mapeamento atual (canais contínuos -> parâmetro)

Decisão inicial, dá pra mudar fácil editando as expressões do `transform1`
ou o próprio script:

| Gesto | Controla |
|---|---|
| Posição da mão (x, y) | `tx`, `ty` do holograma — a esfera segue a mão no ar |
| Mão mais perto/longe da câmera (`scale`) | `sx/sy/sz` — mão perto = esfera maior |
| Pinça (polegar + indicador) | intensidade do "pulso" — pinçado = quieto, aberto = pulsando mais |
| Punho fechado (`fist`) | reservado — dá pra usar como "trigger" de uma ação (ex: enviar comando pro núcleo) |
| Duas mãos afastando (`spread`) | reservado — bom candidato pra rotação ou zoom geral da cena |

Sem mão visível (`present = 0`), o holograma volta a rodar sozinho na
animação idle (`absTime.seconds`) que já estava no `transform1` — o gesto
nunca deixa o holograma "travado" quando você sai de quadro.

## Gestos discretos (novo)

Além dos canais contínuos acima, o script agora detecta **eventos** de
gesto — coisas que "acontecem" uma vez, não um número que muda quadro a
quadro. A lógica fica em dois arquivos novos:

- `hand_geometry.py` — geometria pura da mão (distância, punho, palma
  aberta, garra, joia). Compartilhado pelo `hand_osc.py` e pelo `gestures.py`.
- `gestures.py` — a classe `GestureDetector`: junta velocidade/duração
  pra transformar os landmarks crus em eventos como "agarrar" ou "jogar".
  Os limiares (`THRESH`, no topo do arquivo) são um primeiro palpite —
  bem provável precisar ajustar depois de testar ao vivo (rode com
  `--debug-gestos` pra ver os números saindo da sua mão de verdade).
- `pc_actions.py` — o que acontece no Windows quando um gesto vira ação
  real (abrir Chrome, tirar print). Tem um "kill switch" de pânico embutido.
- `test_gestures_offline.py` — teste sem câmera nenhuma (mão "falsa", só
  pontos fixos) pra provar que a lógica não quebra. Roda com
  `python test_gestures_offline.py`. Não substitui testar ao vivo.
- `world.py` — fase 1: o "mundo" de itens de teste (esfera, cubo,
  pirâmide) que dá pra agarrar/jogar/empurrar/puxar/amassar de verdade —
  ver seção abaixo. `test_world_offline.py` testa isso sem webcam nem
  TouchDesigner. Mantido intacto, disponível via `--legacy-shapes`.
- `world_fs.py` — **fase 2 (padrão desde 03/09/2026)**: troca as formas
  genéricas por navegação de arquivos/pastas REAIS do PC (pasta=esfera,
  arquivo=cubo, botão "◀ voltar"=torus). Entrar numa pasta = segurar
  parado (gesto `core_trigger`) em cima dela; voltar = agarrar o botão
  fixo; amassar é sempre dry-run (nunca apaga nada de verdade); segurar
  parado num arquivo abre ele de verdade. `test_world_fs_offline.py`
  testa tudo isso com uma pasta temporária real, sem webcam/TD.

Vocabulário implementado (ver `docs/plano.html` seção 05 pro raciocínio
por trás de cada um — Iron Man 1/2, Avengers, e o projeto real
`jaredrhod/barehands`):

| Gesto | OSC | Ação de PC (se `--enable-pc-actions`) |
|---|---|---|
| Agarrar (punho fecha parado) | `/gesture/grab` | arma o próximo gesto |
| Jogar (punho + swipe rápido + solta) | `/gesture/throw` (+ `throw_dx/dy/speed`) | — |
| Empurrar / soltar devagar | `/gesture/push`, `/gesture/release` | — |
| Puxar pra si (punho + `scale` subindo rápido) | `/gesture/pull` | — |
| Amassar (pinça fechando muito rápido) | `/gesture/crush` | — |
| Subir / descer sustentado | `/gesture/up`, `/gesture/down` | — |
| Girar (ângulo entre as 2 mãos mudando) | `/hands/rotate_delta_deg` (contínuo) | — |
| Bater palma (2 mãos se aproximando rápido) | `/gesture/clap` | — |
| A garra (forma segurada ~1.6s + fecha rápido) | `/gesture/claw_snap` (+ `/gesture/claw_charge` contínuo, 0-1) | — |
| Joia parada | `/gesture/thumbsup` | **tira print da tela** |
| Dois "agarrar" seguidos (< 0.6s) | `/gesture/doubletap` | **abre o Chrome** |
| Pânico (2 mãos abertas e paradas por 1s) | `/gesture/panic` (0/1, é estado, não contador) | **desliga tudo acima** até um "agarrar" claro |

**Importante sobre o lado do TouchDesigner:** os gestos de evento
(`/gesture/grab`, `/gesture/throw`, etc., exceto `panic`) mandam um
**contador** que incrementa a cada disparo (1, 2, 3...), não um pulso
0/1 — porque o OSC In CHOP só guarda o último valor recebido, e um pulso
0/1 mandado no mesmo frame vira sempre "1" pro TD (nunca some sozinho). O
jeito certo de reagir no patch é detectar **mudança** desse valor (ex.
num CHOP Execute, ou comparando com o valor do frame anterior), não
`== 1`. Essa parte (wiring de verdade dentro do `.toe`, com efeito visual
por gesto) ainda não foi feita — é o próximo passo.

## Itens de teste (agarrar/jogar/empurrar/puxar/amassar de verdade)

Até aqui, agarrar/jogar/empurrar/puxar/amassar disparavam eventos mas não
tinham nada de verdade pra reagir no espaço — só dava pra confirmar que o
gesto foi *detectado*, não como ele se *sente* pegando algo. `world.py`
resolve isso com 3 formas soltas no espaço (esfera, cubo, torus) que
seguem física bem simples (atrito + paredes invisíveis, sem colisão entre
elas). São itens **genéricos, sem ligação com arquivo nenhum ainda** —
decisão registrada no `docs/plano_live.html`: primeiro validar os gestos
com formas de teste, só depois trocar por arquivos/pastas reais do PC (e
mesmo aí, começando em modo simulado, sem deletar/mover nada de verdade).

| Gesto | O que faz com o item |
|---|---|
| Agarrar perto de um item | item gruda na mão (`held`) e passa a segui-la |
| Jogar (com item na mão) | solta com a velocidade/direção do arremesso, desacelera com atrito |
| Empurrar (com item na mão) | solta com um "tranco" pra longe (eixo de profundidade) |
| Soltar devagar (com item na mão) | só larga ali mesmo, sem embalo |
| Puxar (com item na mão) | aproxima o item (eixo de profundidade) |
| Amassar (perto de um item, com ou sem segurar) | item "some" e reaparece sozinho no lugar de origem depois de ~0.8s |
| Mão sai de quadro com item na mão | solta o item em vez de deixar preso flutuando |

Manda por OSC (`/item/0`, `/item/1`, `/item/2`, ver docstring do
`hand_osc.py`). **Do lado do TouchDesigner já está feito**: cada item tem
sua própria geometria dentro do `geo1` (`item0_shape`/`item1_shape`/
`item2_shape` → `item0_xform`/`item1_xform`/`item2_xform` → `merge_items`
→ `merge_all`, junto com o `transform1` original do holograma → `null1`),
com `tx/ty/tz` e escala ligados nos canais OSC pelo mesmo padrão seguro
(`.chan(...)` com fallback pra 0 se o canal ainda não existir). São 3
formas **esfera, cubo e torus** — o plano original era esfera/cubo/
pirâmide, mas o TouchDesigner deste projeto usa o sistema de POPs (não
SOP clássico) e não tem primitivo de pirâmide pronto, então o 3º virou um
torus (só estética, não muda gesto nenhum).

## Câmera de fundo (holograma sobre a imagem real)

Até aqui o holograma renderizava sobre um fundo próprio, sem ligação com a
imagem da webcam — só a janela de preview do `hand_osc.py` (feita com
OpenCV) mostrava a câmera, e separada do TouchDesigner. Agora o
TouchDesigner também lê a câmera direto (`videodevin1`, um **Video Device
In TOP** que já existia no projeto, sobra de uma experiência antiga de
detecção por blob — ver abaixo) e compõe o holograma por cima dela, do
jeito que aparece nos filmes/vídeos de referência.

Wiring (dentro de `/project1`, fora do `geo1`):

```
render1 (3D, fundo transparente: bgcolora=0) ──┐
                                                 ├─► out1 (Over TOP) ──► exibido no /perform (Perform Window)
videodevin1 (webcam ao vivo, já ativado) ───────┘
```

`render1` já tinha o fundo com alpha 0 configurado (bom pra composição, não
precisou mudar nada nele). `/project1` é um Container COMP cujo parâmetro
`top` já apontava pra `./out1` — então bastou criar o `out1` com esse nome
exato pra ele aparecer automaticamente na Perform Window (`F1` ou o COMP
`/perform`), sem precisar reconfigurar a janela de exibição. Testado ao
vivo nesta sessão: a esfera aparece flutuando sobre a imagem real da
câmera, confirmado por captura de tela.

**Risco técnico — confirmado ao vivo**: `videodevin1` e o `hand_osc.py`
(Python, via OpenCV) NÃO conseguem abrir a mesma webcam ao mesmo tempo —
testado com os dois processos rodando de verdade, o `videodevin1` falha
com `Error: Failed to start video` assim que a câmera já está em uso pelo
Python. O holograma em si não é afetado (pânico/garra continuam reagindo
por OSC normalmente); só o fundo de câmera fica preto. Por enquanto,
`videodevin1.active` fica desligado durante os testes de gesto — a
composição com câmera de fundo só funciona sozinha, sem `hand_osc.py`
rodando junto. Solução definitiva (não implementada): o TouchDesigner ler
a câmera sozinho e processar os landmarks a partir de dentro dele (Script
CHOP/TOP chamando mediapipe embutido), eliminando o processo Python
separado.

Verificado ao vivo em 02/09/2026 (checagem separada, depois desta sessão
de implementação): o `active` tinha ficado `True` no arquivo salvo apesar
da intenção acima — corrigido via Textport (`op('/project1/videodevin1').par.active = False`,
confirmado com `.eval()`, projeto salvo). Lição prática: depois de mudar
um parâmetro por Python, sempre reconferir com `.eval()` e salvar
explicitamente (`project.save()`), em vez de assumir que uma ação de UI
cobriu isso.

Nota histórica: `videodevin1` → `blur1` → `thresh1` → `blobtrack1` é uma
cadeia de detecção de mão por **blob tracking** (threshold + blur +
contorno) que existia no projeto de uma tentativa anterior, abandonada em
favor do MediaPipe via Python (mais preciso, 21 landmarks por mão em vez
de um blob genérico). Ficou órfã na rede (sem saída conectada) — não foi
removida porque não atrapalha nada e não estava no escopo desta sessão.

## Ações de PC — segurança

Por padrão (`python hand_osc.py`, sem flag) nenhuma ação de PC roda de
verdade: o console só imprime o que faria. Só liga com:

```bash
python hand_osc.py --enable-pc-actions
```

E mesmo ligado, o **gesto de pânico** (as duas mãos abertas e paradas por
1 segundo) desliga tudo instantaneamente, e só volta depois de um
"agarrar" claro e intencional — pensado como o "desliga tudo" antes de
confiar automação de verdade nas mãos.

## Gatilho pro núcleo (fase 10)

Segurar o punho fechado e **parado por ~1.5s** dispara o gesto
`core_trigger` (distinto de "agarrar", que é só a transição rápida
abrir→fechar usada pra manipular os itens de teste) — `pc_actions.py`
manda esse gatilho pro núcleo do Jarvis via `jarvis ask "<comando>"`
(CLI, mesma já validada na fase 1), numa thread separada pra não travar o
rastreamento de mão enquanto espera a resposta do LLM.

Como ainda não existe entrada de voz (fase 6), o comando por enquanto é
um texto fixo — configurável via `--nucleo-command`:

```bash
python hand_osc.py --enable-pc-actions --nucleo-command "que horas são?"
```

A resposta só aparece no console por enquanto (`[pc_actions] núcleo ->
...`) — ainda não tem reação visual no holograma nem saída de voz (isso é
fase 11, junto com o resto da interface unificada). Testado offline em
`test_gestures_offline.py` (teste 8); falta testar ao vivo com a mão de
verdade e com o `jarvis` de fato instalado rodando a chamada real.

## Próximos passos (ver `docs/plano_live.html`)

- Testar ao vivo o gatilho do núcleo (`core_trigger`) com a mão de
  verdade e o `jarvis ask` rodando pra valer (`--enable-pc-actions`).
- Calibrar o `THRESH` de `gestures.py` com a mão de verdade na frente da
  webcam (`--debug-gestos`) — 1º teste ao vivo mostrou que os gestos de
  manipulação (agarrar/jogar/empurrar) ainda não são precisos; decisão do
  usuário é esperar trocar de webcam antes de calibrar fino.
- ~~Fazer o wiring de verdade dentro do `.toe`~~ **Feito em 03/09/2026**,
  por script colado no Textport (o acesso de tela pro TouchDesigner
  continuou bloqueado pelo mesmo bug de permissão desta sessão). Criada
  uma cadeia de detecção de eventos dentro de `/project1/geo1`
  (`gesture_delay` → `gesture_diff` → `gesture_pulse`, um Delay CHOP +
  Math CHOP em subtração + Lag CHOP) que transforma o contador de cada
  gesto (`/gesture/grab`, `/gesture/throw`, etc.) num "flash" 0→1 que
  sobe rápido e desce em ~0.4s. Esse flash é somado como um "kick" de
  escala no `transform1` — cada gesto empurra o tamanho do holograma pra
  cima ou pra baixo por um instante (agarrar encolhe, bater palma/jogar/
  empurrar crescem, amassar encolhe forte, etc.). De quebra, corrigido um
  bug real: o `claw_charge` só somava na escala quando a mão **não**
  estava visível (nunca aparecia durante a garra de verdade) — movido pro
  branch certo, junto com o `core_trigger_charge` da fase 10. **Testado ao vivo (03/09/2026)**: agarrar, bater
  palma, garra (carregamento agora visível durante o hold, corrigindo o
  bug) e o gatilho do núcleo reagindo na esfera — usuário confirmou
  "reagiu quase tudo", coeficientes bons no primeiro palpite. A
  imprecisão restante é atribuída à qualidade da webcam atual (mesma
  causa da calibração do THRESH, ver Decisão 3 no plano).

**Rodada 2 (03/09/2026)**: reações diferenciadas por gesto, não só
um kick de escala compartilhado — jogar empurra `tx/ty` na direção
real do arremesso (`gesture/throw_dx`/`throw_dy`); amassar virou um
squash de verdade (`sy` afunda -0.55, `sx/sz` incham +0.15, em vez de
encolher tudo igual); subir/descer empurram `ty` de verdade além do
bump de escala; bater palma e doubletap somam um giro extra em
`rx/ry`. Salvo e confirmado pelo usuário. **Testado ao vivo**: jogar e
amassar não reagiram na 1ª tentativa — não era bug de wiring, era o
gesto físico não passando dos limiares de velocidade/pinça (mesma
imprecisão da webcam já conhecida); com movimento mais definido,
confirmado funcionando.
- **Fase 2 dos itens — implementada e testada AO VIVO com sucesso
  (03/09/2026)**: `world_fs.py` substitui as formas de teste por
  navegação de arquivos/pastas REAIS do PC, a partir do Desktop do
  usuário (decisão tomada com ele — configurável via `--fs-root`).
  Segurar parado (`core_trigger`) numa pasta entra nela; um botão fixo
  "◀ voltar" sobe um nível; amassar continua sempre em modo simulado
  (dry-run, nunca apaga de verdade); segurar parado num arquivo abre
  ele de verdade. Pastas com mais de 3 itens só mostram os primeiros
  por enquanto (paginação fica pra depois). Testado offline com pasta
  temporária real e depois ao vivo com o Desktop de verdade +
  TouchDesigner. **Achado do teste ao vivo**: só o item 0 respondia ao
  agarrar — não era bug de wiring (conferido via Textport: expressões e
  conexões dos 3 itens idênticas e corretas), era o item 0 ficando
  "preso" sem soltar de verdade por imprecisão da webcam ao detectar a
  mão abrindo, bloqueando silenciosamente o próximo agarrar. Log de
  diagnóstico confirmou a causa; soltando a mão de vez (tirando de
  quadro) entre um item e outro, os 3 funcionam normalmente. **Dica de
  uso**: sempre solte claramente um item antes de tentar agarrar outro.
- Decidir se compensa mover a leitura de câmera pra dentro do
  TouchDesigner (ver risco da webcam compartilhada acima) — só assim dá
  pra ter câmera de fundo + gestos ao mesmo tempo.
- Fase de voz: usar a arquitetura do `jaredrhod/backtalk` como referência
  (faster-whisper + Kokoro TTS local) — decisão registrada no
  `docs/plano_live.html`.
