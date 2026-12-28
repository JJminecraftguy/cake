"""Writes the test commands: fixed replies plus static evaluations of random positions."""
import random

print("name")
print("set hashsize 64")
print("set book 0")
print("initcake")
print("get max_dbpieces")
print("set check_wld_dir nowhere")

rng = random.Random(1)
for _ in range(2000):
    squares = rng.sample(range(1, 33), rng.randint(2, 24))
    split = rng.randint(max(1, len(squares) - 12), min(12, len(squares) - 1))
    sides = []
    for colour, chosen in (("W", squares[:split]), ("B", squares[split:])):
        pieces = []
        for s in chosen:
            crowning = s <= 4 if colour == "W" else s >= 29
            pieces.append(("K" if crowning or rng.random() < 0.2 else "") + str(s))
        sides.append(colour + ",".join(pieces))
    print(f"staticevaluation {rng.choice('BW')}:{sides[0]}:{sides[1]}")
