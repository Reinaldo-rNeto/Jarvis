"""
world_fs.py — Fase 2: navegação de arquivos/pastas REAIS do PC com gesto,
substituindo as 3 formas genéricas de teste do `world.py` (fase 1) por
representações de itens de verdade do sistema de arquivos.

Decisões tomadas com o usuário em 03/09/2026 (ver docs/plano_live.html e
[[Jarvis-Holograma - Decisoes do Projeto]], Decisão 4):

1) Entrar numa pasta: segurar o punho fechado e PARADO (~1.5s) em cima do
   item de pasta. Reaproveita o MESMO gesto físico do gatilho pro núcleo
   ("core_trigger", ver gestures.py/pc_actions.py) -- não é um gesto novo.
   A diferença é só de CONTEXTO: se a mão está perto de um item de
   pasta/arquivo quando o hold completa, o evento é "reclamado" por aqui
   (entra na pasta, ou abre o arquivo) e NÃO chama o núcleo (jarvis ask)
   nesse disparo. Ver try_claim_core_trigger() -- hand_osc.py chama esse
   método antes de despachar o evento pro pc_actions.ActionExecutor.

2) Voltar pra pasta anterior: item fixo "◀ voltar" (reaproveita o shape
   torus, que era o 3º item genérico da fase 1) sempre ocupa o slot 0
   quando dá pra voltar (ou seja, current_dir != root_dir). Agarrar esse
   item (gesto "grab" normal, sem hold) volta um nível na hora -- sem
   gesto novo pra aprender.

3) Pastas com mais itens que os slots disponíveis (hoje só 3, um fixo por
   índice OSC /item/N/...): por enquanto só mostra os primeiros pela
   ordem (pastas antes de arquivos, alfabético dentro de cada grupo). Os
   demais ficam de fora -- paginação fica pra depois, quando isso já
   estiver validado ao vivo.

4) "Amassar" (crush) num item = SEMPRE dry-run. Nunca apaga nada de
   verdade -- só esconde o item por um instante (mesmo feedback visual da
   fase 1) e loga "(simulado) apagaria: <caminho>". Decisão de segurança
   já registrada antes (Decisão 2) reafirmada explicitamente pra Fase 2.

5) Segurar parado (core_trigger) em cima de um ARQUIVO (não pasta) ABRE o
   arquivo de verdade (os.startfile no Windows) -- ação não-destrutiva,
   mesmo padrão já usado em pc_actions.py pras outras ações de PC (não
   passa por dry-run, porque não é uma ação que perde dado nenhum).

6) Jogar/empurrar/soltar/puxar (throw/push/release/pull) continuam só
   cosméticos por enquanto (mesma física da fase 1, sem mexer no arquivo
   de verdade) -- não foi pedido nenhum significado real pra eles ainda
   (ex. "jogar = mover pra outra pasta"). Fica registrado aqui como uma
   decisão futura em aberto, não implementada.

Mapeamento de shape (reaproveita os 3 primitivos que o TouchDesigner já
tem prontos -- spherePOP/boxPOP/torusPOP, ver
[[Jarvis-Holograma - Itens Fisicos (world.py)]] / world.py):
    pasta            -> esfera (SHAPE_FOLDER = 0)
    arquivo          -> cubo   (SHAPE_FILE   = 1)
    botão "voltar"   -> torus  (SHAPE_BACK   = 2), só existe fora da raiz

Zero geometria nova no TouchDesigner é necessária pra essa primeira
versão -- é só uma re-rotulagem do que já existia. Nomes de arquivo/pasta
como texto na cena (label real em vez de só a forma) fica pendente de
wiring novo no `.toe` (precisa de Text TOP/DAT, ver
[[Jarvis-Holograma - Reacoes Visuais Pendentes (bug computer-use)]] pro
motivo de isso não ter sido feito ainda: acesso de tela pro TD segue
bloqueado, tudo por Textport).

Uso (dentro de hand_osc.py, no lugar de world.World()):
    world = FSWorld(root_dir=r"C:\\Users\\SEU_USUARIO\\Desktop")
    ...
    world.update(dt, t_gest, hand_world, events_hand0)
    for item in world.snapshot():
        osc.send_message(f"/item/{item['idx']}/shape", item["shape"])
        ...
    # separado do update() normal -- só pro gesto core_trigger, ver acima:
    if etype == "core_trigger" and world.try_claim_core_trigger(hand_world):
        continue  # não chama o núcleo nesse disparo

Teste offline (sem webcam, sem TouchDesigner) em test_world_fs_offline.py,
com uma pasta temporária de verdade -- mesmo espírito de
test_world_offline.py.
"""

import math
import os

# --- espaço do mundo (mesma escala de world.py) ----------------------------
BOUNDS_X = (-2.2, 2.2)
BOUNDS_Y = (-1.6, 1.6)
BOUNDS_Z = (-1.5, 1.5)

DRAG = 2.2
PICKUP_RADIUS = 0.9
THROW_SPEED_SCALE = 2.2
PUSH_KICK_VZ = 2.0
PULL_STEP_DZ = 0.35
CRUSH_HIDE_SECONDS = 0.8   # tempo "sumido" depois do crush (dry-run) antes de reaparecer sozinho

SHAPE_FOLDER, SHAPE_FILE, SHAPE_BACK = 0, 1, 2

SLOT_POSITIONS = [(-1.3, 0.0, 0.0), (0.0, 0.0, 0.0), (1.3, 0.0, 0.0)]
NUM_SLOTS = len(SLOT_POSITIONS)

DEFAULT_ROOT = os.path.join(os.path.expanduser("~"), "Desktop")


class FSItem:
    __slots__ = (
        "idx", "shape", "path", "name", "is_back", "is_empty",
        "home", "x", "y", "z", "vx", "vy", "vz", "held", "hidden_until",
    )

    def __init__(self, idx, shape, path, is_back, is_empty, pos):
        self.idx = idx
        self.shape = shape
        self.path = path                    # None pro botão de voltar e pro slot vazio
        self.name = os.path.basename(path) if path else ("◀ voltar" if is_back else "")
        self.is_back = is_back
        self.is_empty = is_empty            # slot sem item de verdade (pasta com poucos itens)
        self.home = pos
        self.x, self.y, self.z = pos
        self.vx = self.vy = self.vz = 0.0
        self.held = False
        self.hidden_until = None            # None = visível; senão, timestamp de quando volta (crush)

    def respawn(self):
        self.x, self.y, self.z = self.home
        self.vx = self.vy = self.vz = 0.0
        self.held = False
        self.hidden_until = None

    def dist_to(self, wx, wy):
        return math.hypot(self.x - wx, self.y - wy)


class FSWorld:
    """Mesma ideia de World (fase 1), mas os itens vêm da listagem real de
    `current_dir` em vez de um layout fixo. Só a mão 0 navega/manipula item
    por vez (mesma decisão já usada na fase 1)."""

    def __init__(self, root_dir=None, dry_run_delete=True, on_action=None):
        self.root_dir = os.path.abspath(root_dir or DEFAULT_ROOT)
        self.current_dir = self.root_dir
        self.stack = []                      # pilha de pastas-mãe, pra "voltar"
        self.held_idx = None
        self.dry_run_delete = dry_run_delete  # sempre True por padrão -- ver decisão 4 no topo do arquivo
        self.on_action = on_action or (lambda msg: print(f"[world_fs] {msg}"))
        self.items = []
        self._relist()

    # --- listagem do sistema de arquivos --------------------------------
    def _list_entries(self):
        try:
            names = os.listdir(self.current_dir)
        except OSError as e:
            self.on_action(f"não consegui listar '{self.current_dir}': {e}")
            return []
        folders, files = [], []
        for name in sorted(names, key=str.lower):
            if name.startswith("."):
                continue  # ignora ocultos (ex. .git, .DS_Store) -- não é o que o usuário quer ver
            full = os.path.join(self.current_dir, name)
            (folders if os.path.isdir(full) else files).append(full)
        return folders + files  # pastas primeiro, depois arquivos; alfabético dentro de cada grupo

    def _relist(self):
        """Reconstrói self.items a partir do current_dir. Chamado ao
        iniciar, ao entrar numa pasta e ao voltar."""
        show_back = len(self.stack) > 0
        entries = self._list_entries()
        max_entries = NUM_SLOTS - 1 if show_back else NUM_SLOTS
        entries = entries[:max_entries]

        slots = []
        if show_back:
            slots.append((SHAPE_BACK, None, True, False))
        for path in entries:
            shape = SHAPE_FOLDER if os.path.isdir(path) else SHAPE_FILE
            slots.append((shape, path, False, False))
        while len(slots) < NUM_SLOTS:
            slots.append((SHAPE_FOLDER, None, False, True))  # slot vazio (pasta com poucos itens)

        self.items = [
            FSItem(i, shape, path, is_back, is_empty, SLOT_POSITIONS[i])
            for i, (shape, path, is_back, is_empty) in enumerate(slots)
        ]
        self.held_idx = None

    # --- navegação ---------------------------------------------------------
    def _enter_folder(self, path):
        self.stack.append(self.current_dir)
        self.current_dir = path
        self.on_action(f"entrou em: {path}")
        self._relist()

    def _go_back(self):
        if not self.stack:
            return
        self.current_dir = self.stack.pop()
        self.on_action(f"voltou pra: {self.current_dir}")
        self._relist()

    def _open_file(self, path):
        self.on_action(f"abrindo arquivo: {path}")
        if hasattr(os, "startfile"):
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except OSError as e:
                self.on_action(f"não consegui abrir '{path}': {e}")
        else:
            # plataforma sem os.startfile (ex. rodando teste fora do Windows) -- só simula
            self.on_action(f"(simulado -- sem os.startfile nessa plataforma) abriria: {path}")

    def try_claim_core_trigger(self, hand_pos):
        """Chamado pelo hand_osc.py quando o gesto 'core_trigger' (punho
        fechado e parado ~1.5s) dispara. Se a mão estiver perto de um item
        de pasta/arquivo nesse momento, o evento é 'reclamado' aqui (entra
        na pasta ou abre o arquivo) e devolve True -- nesse caso o
        hand_osc.py NÃO deve chamar o núcleo (jarvis ask) nesse disparo.
        Devolve False se não tinha item por perto (comportamento normal:
        chama o núcleo)."""
        if hand_pos is None:
            return False
        target = self._find_nearest(*hand_pos)
        if target is None or target.is_back or target.path is None:
            return False
        if os.path.isdir(target.path):
            self._enter_folder(target.path)
        else:
            self._open_file(target.path)
        return True

    # --- manipulação física (mesmo espírito de world.py) --------------
    def _held(self):
        return self.items[self.held_idx] if self.held_idx is not None else None

    def _find_nearest(self, wx, wy):
        best, best_d = None, PICKUP_RADIUS
        for it in self.items:
            if it.is_empty or it.hidden_until is not None:
                continue
            d = it.dist_to(wx, wy)
            if d <= best_d:
                best, best_d = it, d
        return best

    def _release(self, item):
        item.held = False
        if self.held_idx == item.idx:
            self.held_idx = None

    def update(self, dt, t, hand_pos, events):
        held = self._held()

        if hand_pos is None and held is not None:
            held.vx = held.vy = held.vz = 0.0
            self._release(held)
            held = None

        for e in events:
            etype = e["type"]

            if etype == "grab":
                if held is not None:
                    # diagnóstico (03/09/2026): usuário relatou "grab aparece no console mas
                    # o item não muda" -- isso aqui confirma se a causa é "já tinha item
                    # segurado" (o mais provável, ver nota abaixo) ou outra coisa
                    self.on_action(
                        f"grab ignorado -- já tá segurando item {held.idx} ('{held.name}'); "
                        f"solte primeiro (mão sai de quadro, ou gesto de soltar/jogar/empurrar)"
                    )
                elif hand_pos is None:
                    pass
                else:
                    cand = self._find_nearest(*hand_pos)
                    if cand is None:
                        self.on_action(f"grab perto de nada -- nenhum item dentro do alcance de {hand_pos}")
                    elif cand.is_back:
                        self._go_back()  # reconstrói self.items -- para de processar mais eventos deste frame
                        return
                    else:
                        cand.held = True
                        self.held_idx = cand.idx
                        held = cand

            elif etype == "throw" and held is not None:
                held.vx = e.get("dx", 0.0) * THROW_SPEED_SCALE
                held.vy = e.get("dy", 0.0) * THROW_SPEED_SCALE
                held.vz = 0.0
                self._release(held)
                held = None

            elif etype == "push" and held is not None:
                held.vz = PUSH_KICK_VZ
                held.vx = held.vy = 0.0
                self._release(held)
                held = None

            elif etype == "release" and held is not None:
                held.vx = held.vy = held.vz = 0.0
                self._release(held)
                held = None

            elif etype == "pull" and held is not None:
                held.z = max(BOUNDS_Z[0], held.z - PULL_STEP_DZ)

            elif etype == "crush":
                target = held
                if target is None and hand_pos is not None:
                    target = self._find_nearest(*hand_pos)
                if target is not None and not target.is_back and target.path is not None:
                    self._release(target)
                    target.vx = target.vy = target.vz = 0.0
                    target.hidden_until = t + CRUSH_HIDE_SECONDS
                    self.on_action(f"(simulado -- dry-run, nada foi apagado de verdade) apagaria: {target.path}")
                    held = None

        # física + estado de cada item (igual world.py)
        for it in self.items:
            if it.is_empty:
                continue
            if it.hidden_until is not None:
                if t >= it.hidden_until:
                    it.respawn()
                continue
            if it.is_back:
                continue  # botão de voltar não tem física, fica fixo no slot 0

            if it.held and hand_pos is not None:
                it.x, it.y = hand_pos
                it.vx = it.vy = it.vz = 0.0
                continue

            decay = math.exp(-DRAG * dt)
            it.vx *= decay
            it.vy *= decay
            it.vz *= decay
            it.x += it.vx * dt
            it.y += it.vy * dt
            it.z += it.vz * dt

            if it.x < BOUNDS_X[0] or it.x > BOUNDS_X[1]:
                it.x = max(BOUNDS_X[0], min(BOUNDS_X[1], it.x))
                it.vx = 0.0
            if it.y < BOUNDS_Y[0] or it.y > BOUNDS_Y[1]:
                it.y = max(BOUNDS_Y[0], min(BOUNDS_Y[1], it.y))
                it.vy = 0.0
            if it.z < BOUNDS_Z[0] or it.z > BOUNDS_Z[1]:
                it.z = max(BOUNDS_Z[0], min(BOUNDS_Z[1], it.z))
                it.vz = 0.0

    def snapshot(self):
        """Lista de dicts pronta pra virar mensagens OSC, uma por item --
        mesmos campos de world.py + name/path/is_folder/is_back pra já
        deixar pronto o dia que o TouchDesigner ganhar texto de verdade."""
        out = []
        for it in self.items:
            visible = (not it.is_empty) and it.hidden_until is None
            out.append({
                "idx": it.idx,
                "shape": it.shape,
                "x": it.x, "y": it.y, "z": it.z,
                "held": it.held,
                "visible": visible,
                "scale": (1.15 if it.held else 1.0) if visible else 0.0,
                "name": it.name,
                "path": it.path or "",
                "is_folder": bool(it.path and os.path.isdir(it.path)),
                "is_back": it.is_back,
            })
        return out
