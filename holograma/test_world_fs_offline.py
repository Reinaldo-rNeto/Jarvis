"""
test_world_fs_offline.py — teste manual, sem webcam nem TouchDesigner, da
Fase 2 (navegação de arquivos/pastas reais). Usa uma pasta temporária de
verdade no disco (tempfile) em vez do Desktop do usuário, pra rodar em
qualquer máquina sem mexer em nada real. Mesmo espírito de
test_world_offline.py.

Rodar: python test_world_fs_offline.py
"""

import os
import shutil
import tempfile

from world_fs import FSWorld, SHAPE_FOLDER, SHAPE_FILE, SHAPE_BACK, NUM_SLOTS


def step(world, dt, t, hand_pos, events=()):
    world.update(dt, t, hand_pos, list(events))


def make_tree():
    """
    root/
      Alfa/            (pasta)
        nota.txt
      Beta/             (pasta)
      arquivo1.txt
      arquivo2.txt
    """
    root = tempfile.mkdtemp(prefix="jarvis_fs_test_")
    os.makedirs(os.path.join(root, "Alfa"))
    os.makedirs(os.path.join(root, "Beta"))
    with open(os.path.join(root, "Alfa", "nota.txt"), "w") as f:
        f.write("nota de teste")
    with open(os.path.join(root, "arquivo1.txt"), "w") as f:
        f.write("conteudo 1")
    with open(os.path.join(root, "arquivo2.txt"), "w") as f:
        f.write("conteudo 2")
    return root


actions_log = []
root = make_tree()
try:
    w = FSWorld(root_dir=root, on_action=lambda msg: actions_log.append(msg))

    # 1) na raiz (sem "voltar"), os 3 slots são: Alfa (pasta), Beta (pasta),
    # arquivo1.txt (arquivo) -- pastas antes de arquivos, alfabético dentro
    # de cada grupo; arquivo2.txt fica de fora (só 3 slots)
    snap = w.snapshot()
    assert len(snap) == NUM_SLOTS
    assert snap[0]["shape"] == SHAPE_FOLDER and snap[0]["name"] == "Alfa"
    assert snap[1]["shape"] == SHAPE_FOLDER and snap[1]["name"] == "Beta"
    assert snap[2]["shape"] == SHAPE_FILE and snap[2]["name"] == "arquivo1.txt"
    assert not any(it["is_back"] for it in snap), "não devia ter botão de voltar na raiz"
    print("OK: raiz lista pastas antes de arquivos, alfabético, só os 3 primeiros")

    # 2) segurar parado (core_trigger) perto da pasta Alfa (slot 0) -> entra
    # nela, e o slot 0 passa a ser o botão de voltar
    alfa_pos = (w.items[0].x, w.items[0].y)
    claimed = w.try_claim_core_trigger(alfa_pos)
    assert claimed, "esperava o core_trigger ser reclamado (tinha pasta por perto)"
    assert w.current_dir == os.path.join(root, "Alfa")
    snap = w.snapshot()
    assert snap[0]["is_back"] and snap[0]["shape"] == SHAPE_BACK
    assert snap[1]["shape"] == SHAPE_FILE and snap[1]["name"] == "nota.txt"
    print("OK: core_trigger perto de pasta entra nela (e não chama o núcleo, quem decide isso é o hand_osc.py)")

    # 3) core_trigger longe de qualquer item -> não é reclamado (hand_osc.py
    # segue o fluxo normal e chama o núcleo)
    not_claimed = w.try_claim_core_trigger((10.0, 10.0))
    assert not not_claimed, "longe de qualquer item, não devia reclamar o core_trigger"
    print("OK: core_trigger longe de item não é reclamado (núcleo continua sendo chamado nesse caso)")

    # 4) agarrar o botão de voltar (slot 0) -> volta pra raiz
    back_pos = (w.items[0].x, w.items[0].y)
    step(w, 0.05, 0.0, back_pos, [{"type": "grab"}])
    assert w.current_dir == root, "esperava voltar pra raiz depois de agarrar o botão de voltar"
    assert w.held_idx is None, "o botão de voltar não devia ficar 'held', é um atalho instantâneo"
    print("OK: agarrar o botão de voltar sobe um nível na hora")

    # 5) segurar parado em cima de um ARQUIVO -> tenta abrir (não navega
    # pasta nenhuma); em plataforma sem os.startfile, só loga o simulado
    arquivo1_pos = (w.items[2].x, w.items[2].y)
    claimed_file = w.try_claim_core_trigger(arquivo1_pos)
    assert claimed_file, "esperava o core_trigger ser reclamado perto de um arquivo (abre ele)"
    assert w.current_dir == root, "abrir um arquivo não deveria mudar a pasta atual"
    assert any("abrindo arquivo" in msg for msg in actions_log)
    print("OK: core_trigger perto de arquivo tenta abrir o arquivo (não navega)")

    # 6) "crush" (amassar) num item -> nunca apaga de verdade (dry-run),
    # só esconde e reaparece sozinho depois
    target_path = w.items[2].path
    step(w, 0.05, 5.0, arquivo1_pos, [{"type": "crush"}])
    assert w.items[2].hidden_until is not None, "esperava o item ficar escondido depois do crush"
    assert os.path.exists(target_path), "dry-run NUNCA deveria apagar o arquivo de verdade"
    assert any("simulado" in msg and "apagaria" in msg for msg in actions_log), \
        "esperava um log dizendo que o apagar foi simulado"
    step(w, 0.05, 5.9, arquivo1_pos)
    assert w.items[2].hidden_until is None, "item devia ter reaparecido depois do delay"
    print("OK: amassar (crush) é sempre dry-run -- nunca apaga o arquivo de verdade, só esconde e reaparece")

    # 7) agarrar um arquivo normal (não o botão de voltar) -> comportamento
    # de física normal, igual fase 1 (segue a mão)
    step(w, 0.05, 10.0, arquivo1_pos, [{"type": "grab"}])
    assert w.items[2].held, "esperava o arquivo ficar 'held' depois do grab perto dele"
    step(w, 0.05, 10.05, (0.6, 0.3))
    assert w.items[2].x == 0.6 and w.items[2].y == 0.3, "item segurado devia seguir a mão"
    print("OK: agarrar um arquivo normal (não o botão de voltar) segue a física normal da fase 1")

    # 8) navegar pra Beta (pasta vazia) -> só o botão de voltar aparece,
    # os outros slots ficam vazios (is_empty) e invisíveis
    w2 = FSWorld(root_dir=root, on_action=lambda msg: actions_log.append(msg))
    beta_pos = (w2.items[1].x, w2.items[1].y)  # Beta é o 2º item na raiz
    assert w2.items[1].name == "Beta"
    w2.try_claim_core_trigger(beta_pos)
    assert w2.current_dir == os.path.join(root, "Beta")
    snap2 = w2.snapshot()
    assert snap2[0]["is_back"]
    assert not snap2[1]["visible"] and not snap2[2]["visible"], "pasta vazia: slots sem item devem ficar invisíveis"
    print("OK: pasta vazia mostra só o botão de voltar, resto dos slots fica invisível (scale 0)")

finally:
    shutil.rmtree(root, ignore_errors=True)

print("\nTODOS OS ASSERTS PASSARAM -- world_fs.py roda sem exceção e navegar/entrar/voltar/abrir/amassar (dry-run) fazem o esperado.")
