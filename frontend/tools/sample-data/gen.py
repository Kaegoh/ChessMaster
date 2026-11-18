import sys, json, re, csv, base64, chess, chess.pgn
pgn, assets, out = sys.argv[1:4]
def hk(b):
    s = " ".join(b.fen(en_passant="fen").split()[:3]); a = 2166136261; c = 0x9747b28c
    for ch in s.encode():
        a = ((a ^ ch) * 16777619) & 0xffffffff; c = ((c ^ ch) * 16777619) & 0xffffffff
    return "%08x%03x" % (a, c & 0xfff)
games = []
with open(pgn, encoding="utf-8") as f:
    while (g := chess.pgn.read_game(f)) is not None:
        h = g.headers; b = g.board(); sans = []; ev = False; keys = [hk(b)]
        node = g
        for node in g.mainline():
            sans.append(b.san(node.move)); b.push(node.move)
            if node.eval() is not None: ev = True
            if len(sans) <= 30: keys.append(hk(b))
        if not sans: continue
        term = h.get("Termination", "")
        if b.is_checkmate(): end = "mate"
        elif term == "Time forfeit": end = "time"
        elif term == "Normal": end = "draw" if h.get("Result") == "1/2-1/2" else "resign"
        else: end = "other"
        tc = h.get("TimeControl", "-")
        m = re.match(r"(\d+)\+(\d+)", tc)
        est = int(m[1]) + 40 * int(m[2]) if m else 99999
        cls = "ultrabullet" if est < 30 else "bullet" if est < 180 else "blitz" if est < 480 else "rapid" if est < 1500 else "classical"
        def elo(k):
            try: return int(h.get(k))
            except: return 0
        games.append([h.get("Site","").rsplit("/",1)[-1], h.get("White"), h.get("Black"), elo("WhiteElo"), elo("BlackElo"),
                      h.get("Result"), h.get("ECO"), h.get("Opening"), tc, cls,
                      h.get("UTCDate","").replace(".","-"), end, 1 if ev else 0, " ".join(sans), b.board_fen(), b.peek().uci(), "".join(keys)])
ops = []
for l in "abcde":
    with open(f"{assets}/{l}.tsv", encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            ops.append([r["eco"], r["name"], re.sub(r"\d+\.+\s*", "", r["pgn"]).strip()])
pieces = {}
for p in "wK wQ wR wB wN wP bK bQ bR bB bN bP".split():
    pieces[p] = "data:image/svg+xml;base64," + base64.b64encode(open(f"{assets}/{p}.svg","rb").read()).decode()
json.dump({"games": games, "openings": ops, "pieces": pieces}, open(out, "w"), ensure_ascii=False, separators=(",",":"))
print(len(games), len(ops))
