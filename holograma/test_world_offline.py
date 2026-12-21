"""
test_world_offline.py — teste manual, sem webcam nem TouchDesigner, só pra
garantir que world.py não quebra e que agarrar/jogar/empurrar/puxar/amassar
fazem o que deveriam com uma "mão falsa" (posição fixa por frame, sem ruído
de câmera de verdade). Mesmo espírito do test_gestures_offline.py.

Rodar: python test_world_offline.py
"""

from world import World, SHAPE_SPHERE, SHAPE_BOX, DEFAULT_LAYOUT


def step(world, dt, t, hand_pos, events=()):
    world.update(dt, t, hand_pos, list(events))


# 1) mão perto da esfera (item 0), "grab" -> item fica "held" e passa a
# seguir a mão
w = World()
sphere_pos = DEFAULT_LAYOUT[0][1][:2]
step(w, 0.05, 0.0, sphere_pos, [{"type": "grab"}])
assert w.items[0].held, "esperava a esfera ficar 'held' depois do grab perto dela"
assert w.held_idx == 0

# mão se move -> item segurado deve seguir exatamente
step(w, 0.05, 0.05, (0.7, 0.4))
assert w.items[0].x == 0.7 and w.items[0].y == 0.4, "item segurado devia seguir a mão"
print("OK: agarrar pega o item mais próximo e ele segue a mão")

# 2) "throw" com velocidade -> solta, ganha velocidade, e some depois
# (atrito) até quase parar, sem sair muito das bordas
step(w, 0.05, 0.10, (0.7, 0.4), [{"type": "throw", "dx": 2.0, "dy": 0.0, "speed": 3.0}])
assert not w.items[0].held and w.held_idx is None, "throw deveria soltar o item"
assert w.items[0].vx > 0, "throw deveria dar velocidade positiva em x"
x_after_throw = w.items[0].x
for i in range(60):  # ~1s de física a 60fps
    step(w, 1 / 60, 0.10 + i / 60, None)
assert w.items[0].x > x_after_throw, "item jogado devia ter se movido pra frente antes de parar"
assert abs(w.items[0].vx) < 0.05, "atrito devia ter freado o item quase todo depois de ~1s"
assert World.__module__  # só type-check bobo, evita import sem uso ficar "solto" no linter
print("OK: jogar solta com velocidade e o atrito freia o item")

# 3) "crush" sem segurar nada (só perto) -> item some e reaparece depois
# do delay de respawn
w2 = World()
box_pos = DEFAULT_LAYOUT[1][1][:2]
step(w2, 0.05, 0.0, box_pos, [{"type": "crush"}])
assert w2.items[1].hidden_until is not None, "esperava o item ficar 'escondido' depois do crush"
# ainda não passou o delay -> continua escondido
step(w2, 0.05, 0.05, box_pos)
assert w2.items[1].hidden_until is not None
# passa do delay -> volta pro lugar de origem
step(w2, 0.05, 2.0, box_pos)
assert w2.items[1].hidden_until is None, "item devia ter reaparecido depois do delay"
assert w2.items[1].x == DEFAULT_LAYOUT[1][1][0], "item devia voltar pro lugar de origem (home)"
print("OK: amassar esconde o item e ele reaparece sozinho depois de um tempo")

# 4) mão some no meio do "agarrar" -> item é solto (não fica preso flutuando)
w3 = World()
step(w3, 0.05, 0.0, sphere_pos, [{"type": "grab"}])
assert w3.items[0].held
step(w3, 0.05, 0.05, None)  # mão sumiu
assert not w3.items[0].held and w3.held_idx is None, "sem mão visível, o item devia ser solto"
print("OK: mão sumir solta o item em vez de travar ele preso")

# 5) "pull" com item segurado -> se aproxima (z menor) na hora, direto
w4 = World()
step(w4, 0.05, 0.0, sphere_pos, [{"type": "grab"}])
z_before = w4.items[0].z
step(w4, 0.05, 0.05, sphere_pos, [{"type": "pull"}])
assert w4.items[0].z < z_before, "esperava o item mais perto (z menor) depois do pull"
print("OK: puxar aproxima o item segurado")

# 6) snapshot() sempre devolve um dict por item, com os campos esperados
snap = World().snapshot()
assert len(snap) == len(DEFAULT_LAYOUT)
for it in snap:
    for key in ("idx", "shape", "x", "y", "z", "held", "visible", "scale"):
        assert key in it, f"snapshot sem o campo {key!r}"
print("OK: snapshot() devolve os campos esperados pra virar OSC")

print("\nTODOS OS ASSERTS PASSARAM -- world.py roda sem exceção e agarrar/jogar/amassar/puxar/mão-sumiu fazem o esperado.")
