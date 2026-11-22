# Builds the final report diagrams from one layout: ER diagram (full and compact) and architecture
# Outputs editable .drawio files and .svg files; render PNGs with headless Chrome (see README note at the end)
#   python3 database/diagrams/build_diagrams.py
# Schema transcribed from the local chessmaster catalogue after migrations 001 to 015 (19 November 2026)
import html
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROW, HEAD, WIDTH, GAP_X, GAP_Y = 17, 22, 210, 70, 18
COLS = [0, WIDTH + GAP_X, 2 * (WIDTH + GAP_X), 3 * (WIDTH + GAP_X)]

PG, MONGO, VIEW = 'pg', 'mongo', 'view'
COLOURS = {PG: ('#dae8fc', '#6c8ebf'), MONGO: ('#d5e8d4', '#82b366'), VIEW: ('#f5f5f5', '#999999')}

# name: (kind, column, [(field, type, mark)]); mark PK, FK, PK FK, U or ''
TABLES = {
    'users': (PG, 0, [('user_id', 'bigint', 'PK'), ('username', 'text', 'U'), ('password_hash', 'text', ''),
                      ('role', 'text', ''), ('created_at', 'timestamptz', '')]),
    'app_session': (PG, 0, [('token_hash', 'bytea', 'PK'), ('user_id', 'bigint', 'FK'),
                            ('created_at', 'timestamptz', ''), ('expires_at', 'timestamptz', '')]),
    'playlist': (PG, 0, [('playlist_id', 'bigint', 'PK'), ('user_id', 'bigint', 'FK U'), ('name', 'text', 'U'),
                         ('description', 'text', ''), ('created_at', 'timestamptz', ''),
                         ('updated_at', 'timestamptz', '')]),
    'playlist_game': (PG, 0, [('playlist_id', 'bigint', 'PK FK'), ('game_id', 'text', 'PK FK'),
                              ('added_at', 'timestamptz', ''), ('note', 'text', '')]),
    'game_moves': (MONGO, 0, [('_id = game_id', 'string', 'PK'), ('schema_version', 'int', ''), ('content_hash', 'string', ''),
                              ('initial_fen', 'string', ''), ('source_headers', 'object', ''),
                              ('original_pgn', 'string', ''),
                              ('moves[]: ply, move_number,', 'array', ''),
                              ('  color, san, uci,', '', ''),
                              ('  position_before, clock_ms', '', ''),
                              ('endgame: family, type or null', 'object', '')]),
    'game_analysis': (MONGO, 0, [('_id = game_id', 'string', 'PK'), ('schema_version', 'int', ''), ('content_hash', 'string', ''),
                                 ('source', 'string', ''),
                                 ('score_perspective', 'string', ''), ('evaluations[]: ply, cp or mate', 'array', '')]),
    'explorer_buckets': (MONGO, 0, [('_id: {p: position, b: band}', 'object', 'PK'),
                                    ('cells / sums: move, class,', 'object', ''),
                                    ('  analysed, rating sum, n w d l', '', ''),
                                    ('head docs: b = "head", games', '', '')]),
    'move_quality': (MONGO, 1, [('_id: {p: position, m: move}', 'object', 'PK'), ('san', 'string', ''),
                                ('games', 'int', ''), ('avg_loss, avg_cp_loss', 'double', ''),
                                ('inaccuracies, mistakes, blunders', 'int', ''), ('built_at', 'date', '')]),
    'games': (PG, 1, [('game_id', 'text', 'PK'), ('source', 'text', ''), ('source_url', 'text', ''),
                      ('result', 'text', ''), ('termination', 'text', ''), ('played_at', 'timestamptz', ''),
                      ('rated', 'boolean', ''), ('opening_id', 'bigint', 'FK'), ('time_control_id', 'bigint', 'FK'),
                      ('tournament_id', 'bigint', 'FK'), ('uploaded_by', 'bigint', 'FK U'),
                      ('import_state', 'text', ''), ('content_hash', 'text', 'U'),
                      ('analysis_available', 'boolean', ''), ('imported_at', 'timestamptz', '')]),
    'game_move_tokens': (PG, 1, [('game_id', 'text', 'PK FK'), ('ply_count', 'smallint', ''),
                                 ('tokens', 'int[]', '')]),
    'game_positions': (PG, 1, [('game_id', 'text', 'PK FK'), ('hashes', 'bigint[]', '')]),
    'game_endings': (PG, 1, [('game_id', 'text', 'PK FK'), ('ends_in_mate', 'boolean', '')]),
    'game_rating_sums': (PG, 1, [('game_id', 'text', 'PK FK'), ('rating_sum', 'int', '')]),
    'explorer_pending': (PG, 1, [('op_id', 'bigint', 'PK'), ('game_id', 'text', ''), ('reason', 'text', ''),
                                 ('updates', 'jsonb', ''), ('created_at', 'timestamptz', '')]),
    'opening': (PG, 2, [('opening_id', 'bigint', 'PK'), ('eco', 'text', 'U'), ('name', 'text', 'U')]),
    'time_control': (PG, 2, [('time_control_id', 'bigint', 'PK'), ('notation', 'text', 'U'),
                             ('base_seconds', 'int', ''), ('increment_seconds', 'int', '')]),
    'tournament': (PG, 2, [('tournament_id', 'bigint', 'PK'), ('source', 'text', 'U'), ('event_kind', 'text', 'U'),
                           ('source_tournament_id', 'text', 'U'), ('name', 'text', '')]),
    'game_player': (PG, 2, [('game_id', 'text', 'PK FK'), ('color', 'text', 'PK'), ('player_id', 'bigint', 'FK'),
                            ('rating', 'int', ''), ('rating_diff', 'int', ''), ('title_at_game', 'text', '')]),
    'players': (PG, 2, [('player_id', 'bigint', 'PK'), ('source', 'text', ''), ('lichess_id', 'text', 'U'),
                        ('username', 'text', ''), ('country_code', 'text', '')]),
    'v_player_totals': (VIEW, 3, [('player_id', 'bigint', 'U'), ('username', 'text', ''), ('games, won, drew, lost', 'bigint', ''),
                                  ('avg_rating', 'int', '')]),
    'v_player_board': (VIEW, 3, [('player_id', 'bigint', 'U'), ('scope, period', 'text', 'U'),
                                 ('games, won, drew, lost, score', '', ''), ('rating, peak, rating_change', 'int', ''),
                                 ('mix, favourite_opening', '', '')]),
}
ORDER = {0: ['users', 'app_session', 'playlist', 'playlist_game', 'game_moves', 'game_analysis', 'explorer_buckets'],
         1: ['games', 'game_move_tokens', 'game_positions', 'game_endings', 'game_rating_sums', 'explorer_pending', 'move_quality'],
         2: ['opening', 'time_control', 'tournament', 'game_player', 'players'],
         3: ['v_player_totals', 'v_player_board']}
TOP = {3: 'players'}  # column 3 starts level with this table

# (child, child field, parent, parent field, child end, parent end, style)
# Ends: many (zero or many), onemany, zeroone, one; style solid FK, dashed logical link
EDGES = [
    ('app_session', 'user_id', 'users', 'user_id', 'many', 'one', 'fk'),
    ('playlist', 'user_id', 'users', 'user_id', 'many', 'one', 'fk'),
    ('playlist_game', 'playlist_id', 'playlist', 'playlist_id', 'many', 'one', 'fk'),
    ('playlist_game', 'game_id', 'games', 'game_id', 'many', 'one', 'fk'),
    ('games', 'uploaded_by', 'users', 'user_id', 'many', 'zeroone', 'fk'),
    ('games', 'opening_id', 'opening', 'opening_id', 'many', 'zeroone', 'fk'),
    ('games', 'time_control_id', 'time_control', 'time_control_id', 'many', 'zeroone', 'fk'),
    ('games', 'tournament_id', 'tournament', 'tournament_id', 'many', 'zeroone', 'fk'),
    ('game_player', 'game_id', 'games', 'game_id', 'many', 'one', 'fk'),
    ('game_player', 'player_id', 'players', 'player_id', 'many', 'one', 'fk'),
    ('game_move_tokens', 'game_id', 'games', 'game_id', 'zeroone', 'one', 'fk'),
    ('game_positions', 'game_id', 'games', 'game_id', 'zeroone', 'one', 'fk'),
    ('game_endings', 'game_id', 'games', 'game_id', 'zeroone', 'one', 'fk'),
    ('game_rating_sums', 'game_id', 'games', 'game_id', 'zeroone', 'one', 'fk'),
    ('explorer_pending', 'game_id', 'games', 'game_id', 'many', 'zeroone', 'logical'),
    ('game_moves', '_id = game_id', 'games', 'game_id', 'zeroone', 'one', 'logical'),
    ('game_analysis', '_id = game_id', 'games', 'game_id', 'zeroone', 'one', 'logical'),
    ('v_player_totals', 'player_id', 'players', 'player_id', 'zeroone', 'one', 'logical'),
    ('v_player_board', 'player_id', 'players', 'player_id', 'many', 'one', 'logical'),
]


def fields_for(name, compact):
    rows = TABLES[name][2]
    if not compact:
        return rows
    linked = {e[1] for e in EDGES if e[0] == name} | {e[3] for e in EDGES if e[2] == name}
    keep = [r for r in rows if r[2] or r[0] in linked]
    hidden = len(rows) - len(keep)
    return keep + ([(f'+ {hidden} more', '', '')] if hidden else [])


def layout(compact):
    box = {}
    for col, names in ORDER.items():
        y = 0
        if col in TOP:
            y = box[TOP[col]][1]
        for n in names:
            h = HEAD + ROW * len(fields_for(n, compact))
            box[n] = (COLS[col], y, WIDTH, h)
            y += h + GAP_Y
    return box


def row_y(box, name, field, compact):
    x, y, w, h = box[name]
    names = [f[0] for f in fields_for(name, compact)]
    return y + HEAD + ROW * names.index(field) + ROW / 2


def routes(box, compact):
    # Orthogonal routes: out of the facing side to a lane in the gap, along the lane, into the other box
    lanes, out = {}, []
    shared = {}
    for child, cf, parent, pf, ce, pe, style, *label in EDGES:
        cx, _, cw, _ = box[child]
        px, _, pw, _ = box[parent]
        cy, py = row_y(box, child, cf, compact), row_y(box, parent, pf, compact)
        if cx == px:
            gap = cx  # same column: lane left of the column; edges to the same key share one lane
            k = (gap, parent, pf, style)
            if k not in shared:
                n = lanes[gap] = lanes.get(gap, 0) + 1
                shared[k] = cx - 8 * n
            lane = shared[k]
            pts = [(cx, cy), (lane, cy), (lane, py), (px, py)]
        else:
            left, right = (child, parent) if cx < px else (parent, child)
            gap = box[left][0] + WIDTH
            k = (gap, parent, pf, style)
            if k not in shared:
                n = lanes[gap] = lanes.get(gap, 0) + 1
                shared[k] = gap + 8 * n
            lane = shared[k]
            sx = cx + cw if cx < px else cx
            ex = px if cx < px else px + pw
            pts = [(sx, cy), (lane, cy), (lane, py), (ex, py)]
        out.append((pts, ce, pe, style, label[0] if label else ''))
    return out


MARK = {
    # Crow's foot ends drawn at a box side, d = direction away from the box (+1 right, -1 left)
    'one': lambda x, y, d: f'M{x + 6 * d},{y - 5} v10 M{x + 10 * d},{y - 5} v10',
    'zeroone': lambda x, y, d: f'M{x + 6 * d},{y - 5} v10',
    'many': lambda x, y, d: f'M{x},{y - 6} L{x + 10 * d},{y} L{x},{y + 6}',
    'onemany': lambda x, y, d: f'M{x},{y - 6} L{x + 10 * d},{y} L{x},{y + 6} M{x + 13 * d},{y - 5} v10',
}
CIRCLE = {'zeroone': 14, 'many': 14}


def svg_er(compact, title):
    box = layout(compact)
    minx = min(b[0] for b in box.values()) - 60
    maxx = max(b[0] + b[2] for b in box.values()) + 20
    maxy = max(b[1] + b[3] for b in box.values()) + 62
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx} -40 {maxx - minx} {maxy + 40}" '
             f'width="{maxx - minx}" height="{maxy + 40}" font-family="Helvetica, Arial, sans-serif">',
             f'<rect x="{minx}" y="-40" width="{maxx - minx}" height="{maxy + 40}" fill="white"/>',
             f'<text x="{minx + 10}" y="-18" font-size="14" font-weight="bold">{html.escape(title)}</text>']
    for pts, ce, pe, style, label in routes(box, compact):
        dash = ' stroke-dasharray="5,3"' if style == 'logical' else ''
        d = 'M' + ' L'.join(f'{x},{y}' for x, y in pts)
        parts.append(f'<path d="{d}" fill="none" stroke="#444" stroke-width="1"{dash}/>')
        if label:
            (x0, y0), (x1, _) = pts[0], pts[1]
            anchor = 'end' if x1 < x0 else 'start'
            parts.append(f'<text x="{x0 - 22 if x1 < x0 else x0 + 22}" y="{y0 - 5}" font-size="9" fill="#333" '
                         f'text-anchor="{anchor}">{html.escape(label)}</text>')
        for (x, y), (nx, _), end in ((pts[0], pts[1], ce), (pts[-1], pts[-2], pe)):
            dirn = 1 if nx > x else -1
            parts.append(f'<path d="{MARK[end](x, y, dirn)}" fill="none" stroke="#444" stroke-width="1"/>')
            if end in CIRCLE:
                parts.append(f'<circle cx="{x + CIRCLE[end] * dirn + 3 * dirn}" cy="{y}" r="3" fill="white" stroke="#444"/>')
    for name, (x, y, w, h) in box.items():
        kind = TABLES[name][0]
        fill, stroke = COLOURS[kind]
        dash = ' stroke-dasharray="4,2"' if kind == VIEW else ''
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white" stroke="{stroke}"{dash}/>')
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{HEAD}" fill="{fill}" stroke="{stroke}"{dash}/>')
        parts.append(f'<text x="{x + 8}" y="{y + 15}" font-size="12" font-weight="bold">{html.escape(name)}</text>')
        for i, (f, t, m) in enumerate(fields_for(name, compact)):
            ty = y + HEAD + ROW * i + 12.5
            weight = ' font-weight="bold"' if 'PK' in m else ''
            style = ' font-style="italic" fill="#666"' if f.startswith('+ ') else ''
            parts.append(f'<text x="{x + 6}" y="{ty}" font-size="9" fill="#555">{m}</text>')
            parts.append(f'<text x="{x + 40}" y="{ty}" font-size="10.5"{weight}{style}>{html.escape(f)}</text>')
            if t:
                parts.append(f'<text x="{x + w - 6}" y="{ty}" font-size="9.5" fill="#666" text-anchor="end">{t}</text>')
    ly = maxy - 42
    legend = [(COLOURS[PG], 'PostgreSQL table', ''), (COLOURS[MONGO], 'MongoDB collection', ''),
              (COLOURS[VIEW], 'Materialised view', '4,2')]
    lx = minx + 10
    for (fill, stroke), label, dash in legend:
        da = f' stroke-dasharray="{dash}"' if dash else ''
        parts.append(f'<rect x="{lx}" y="{ly}" width="14" height="10" fill="{fill}" stroke="{stroke}"{da}/>')
        parts.append(f'<text x="{lx + 20}" y="{ly + 9}" font-size="10">{label}</text>')
        lx += 140
    parts.append(f'<path d="M{lx},{ly + 5} h30" stroke="#444"/><text x="{lx + 36}" y="{ly + 9}" font-size="10">foreign key</text>')
    lx += 110
    parts.append(f'<path d="M{lx},{ly + 5} h30" stroke="#444" stroke-dasharray="5,3"/>'
                 f'<text x="{lx + 36}" y="{ly + 9}" font-size="10">logical link by game_id or player_id (no database constraint)</text>')
    parts.append(f'<text x="{minx + 10}" y="{ly + 26}" font-size="10" fill="#333">Each ready game has exactly two '
                 'game_player rows (deferred trigger) and one row in each derived search table; U marks a column in a unique '
                 'key (games: uploaded_by with content_hash, for uploads only).</text>')
    parts.append('</svg>')
    return '\n'.join(parts)


def drawio_er(compact, page):
    # Editable version: one swimlane per table, one cell per row, edges between row cells
    box = layout(compact)
    cells, ids = [], {}
    arrow = {'one': 'ERmandOne', 'zeroone': 'ERzeroToOne', 'many': 'ERzeroToMany', 'onemany': 'ERoneToMany'}
    for name, (x, y, w, h) in box.items():
        kind = TABLES[name][0]
        fill, stroke = COLOURS[kind]
        tid = f't_{name}'
        dash = 'dashed=1;' if kind == VIEW else ''
        cells.append(f'<mxCell id="{tid}" value="{html.escape(name)}" style="swimlane;fontStyle=1;childLayout=stackLayout;'
                     f'horizontal=1;startSize={HEAD};fillColor={fill};strokeColor={stroke};{dash}horizontalStack=0;'
                     f'resizeParent=1;collapsible=0;marginBottom=0;html=1;fontSize=12;" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        for i, (f, t, m) in enumerate(fields_for(name, compact)):
            rid = f'r_{name}_{i}'
            ids[(name, f)] = rid
            label = html.escape(f'{m}  {f}' + (f' : {t}' if t else '') if m else f'{f}' + (f' : {t}' if t else ''))
            bold = 'fontStyle=1;' if 'PK' in m else ''
            cells.append(f'<mxCell id="{rid}" value="{label}" style="text;strokeColor=none;fillColor=none;align=left;'
                         f'verticalAlign=middle;spacingLeft=6;{bold}fontSize=10;html=1;" vertex="1" parent="{tid}">'
                         f'<mxGeometry y="{HEAD + ROW * i}" width="{w}" height="{ROW}" as="geometry"/></mxCell>')
    for i, (child, cf, parent, pf, ce, pe, style, *label) in enumerate(EDGES):
        dash = 'dashed=1;' if style == 'logical' else ''
        value = html.escape(label[0]) if label else ''
        cells.append(f'<mxCell id="e{i}" value="{value}" style="edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;startArrow={arrow[ce]};'
                     f'endArrow={arrow[pe]};startFill=0;endFill=0;{dash}" edge="1" parent="1" '
                     f'source="{ids[(child, cf)]}" target="{ids[(parent, pf)]}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    return page, cells


# Architecture: boxes (id, label lines, x, y, w, h, kind) and arrows (from, to, label, dashed)
ARCH_BOXES = [
    ('browser', ['Browser', 'React single-page application', 'TypeScript, Vite'], 0, 120, 200, 70, 'client'),
    ('api', ['FastAPI backend (Python 3.12)', '/api routers, session cookie,', 'validation, Server-Timing header'],
     280, 120, 230, 70, 'app'),
    ('pg', ['PostgreSQL 18.6', 'games, players, participants, openings,', 'accounts, sessions, playlists,',
            'search tables, player views, explorer_pending'], 600, 20, 260, 85, PG),
    ('mongo', ['MongoDB 8.0', 'game_moves (moves, positions, PGN, endgame),', 'game_analysis (evaluations),',
               'explorer_buckets (counts), move_quality (cost)'], 600, 205, 260, 85, MONGO),
    ('importer', ['Importer (Python)', 'bulk_import.py for the dataset,', 'build_explorer.py, build_move_quality.py;', 'same parser serves uploads'],
     950, 115, 230, 80, 'app'),
    ('dataset', ['Lichess January 2025', '1M game PGN subset (.zst)'], 950, 300, 230, 50, 'client'),
]
# (from, to, label, points, label x, label y, anchor)
ARCH_ARROWS = [
    ('browser', 'api', 'JSON over HTTP', [(200, 155), (280, 155)], 240, 147, 'middle'),
    ('api', 'pg', 'psycopg 3, parameterised SQL', [(510, 140), (545, 140), (545, 62), (600, 62)], 538, 56, 'end'),
    ('api', 'mongo', 'PyMongo', [(510, 170), (565, 170), (565, 247), (600, 247)], 558, 241, 'end'),
    ('importer', 'pg', '', [(950, 140), (915, 140), (915, 62), (860, 62)], 0, 0, ''),
    ('importer', 'mongo', '', [(950, 170), (895, 170), (895, 247), (860, 247)], 0, 0, ''),
    ('dataset', 'importer', 'streamed', [(1065, 300), (1065, 195)], 1072, 250, 'start'),
]
ARCH_KIND = {'client': ('#fff2cc', '#d6b656'), 'app': ('#f8cecc', '#b85450'), PG: COLOURS[PG], MONGO: COLOURS[MONGO]}


def svg_arch():
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-10 -10 1200 370" width="1200" height="370" '
             'font-family="Helvetica, Arial, sans-serif">', '<rect x="-10" y="-10" width="1200" height="370" fill="white"/>',
             '<defs><marker id="a" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" '
             'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#444"/></marker></defs>']
    for f, t, label, pts, lx, ly, anchor in ARCH_ARROWS:
        both = ' marker-start="url(#a)"' if f == 'browser' else ''
        d = 'M' + ' L'.join(f'{x},{y}' for x, y in pts)
        parts.append(f'<path d="{d}" stroke="#444" fill="none" marker-end="url(#a)"{both}/>')
        if label:
            parts.append(f'<text x="{lx}" y="{ly}" font-size="10" text-anchor="{anchor}" fill="#333">'
                         f'{html.escape(label)}</text>')
    # Logical link between the two stores
    parts.append('<path d="M640,105 L640,205" stroke="#444" stroke-dasharray="5,3" fill="none"/>')
    for i, line in enumerate(['same game_id in both stores;', 'explorer count changes pass', 'through explorer_pending']):
        parts.append(f'<text x="650" y="{140 + 13 * i}" font-size="10" fill="#333">{line}</text>')
    for bid, lines, x, y, w, h, kind in ARCH_BOXES:
        fill, stroke = ARCH_KIND[kind]
        parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{stroke}"/>')
        for i, line in enumerate(lines):
            weight = ' font-weight="bold"' if i == 0 else ''
            parts.append(f'<text x="{x + w / 2}" y="{y + 20 + 15 * i}" font-size="{12 if i == 0 else 10.5}" '
                         f'text-anchor="middle"{weight}>{html.escape(line)}</text>')
    parts.append('</svg>')
    return '\n'.join(parts)


def drawio_arch():
    cells = []
    for bid, lines, x, y, w, h, kind in ARCH_BOXES:
        fill, stroke = ARCH_KIND[kind]
        label = html.escape('<b>' + lines[0] + '</b><br>' + '<br>'.join(lines[1:]))
        cells.append(f'<mxCell id="a_{bid}" value="{label}" style="rounded=1;whiteSpace=wrap;html=1;fillColor={fill};'
                     f'strokeColor={stroke};fontSize=11;" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" '
                     f'width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (f, t, label, *_) in enumerate(ARCH_ARROWS):
        start = 'startArrow=block;startFill=1;' if f == 'browser' else ''
        cells.append(f'<mxCell id="ae{i}" value="{html.escape(label)}" style="endArrow=block;endFill=1;{start}html=1;'
                     f'fontSize=10;" edge="1" parent="1" source="a_{f}" target="a_{t}">'
                     f'<mxGeometry relative="1" as="geometry"/></mxCell>')
    cells.append('<mxCell id="ae_link" value="same game_id in both stores; explorer count changes pass through explorer_pending" '
                 'style="endArrow=none;dashed=1;html=1;fontSize=10;" edge="1" parent="1" source="a_pg" target="a_mongo">'
                 '<mxGeometry relative="1" as="geometry"/></mxCell>')
    return 'Architecture', cells


def drawio_file(pages):
    body = []
    for i, (name, cells) in enumerate(pages):
        body.append(f'<diagram id="p{i}" name="{html.escape(name)}"><mxGraphModel grid="1" gridSize="10" page="1" '
                    f'pageWidth="1169" pageHeight="1654"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                    + ''.join(cells) + '</root></mxGraphModel></diagram>')
    return '<mxfile host="build_diagrams.py">' + ''.join(body) + '</mxfile>\n'


def main():
    (OUT / 'ChessMaster-final-ERD.svg').write_text(
        svg_er(False, 'ChessMaster ER diagram (PostgreSQL migrations 001 to 015, MongoDB collections)'))
    (OUT / 'ChessMaster-final-ERD-compact.svg').write_text(
        svg_er(True, 'ChessMaster ER diagram, keys only (full version in Appendix F)'))
    (OUT / 'ChessMaster-architecture.svg').write_text(svg_arch())
    (OUT / 'ChessMaster-final-diagrams.drawio').write_text(drawio_file([
        drawio_er(False, 'ER diagram (full)'), drawio_er(True, 'ER diagram (keys only)'), drawio_arch()]))
    print('wrote SVG and drawio files to', OUT)


if __name__ == '__main__':
    main()

# PNG export, 2x scale (Chrome headless):
#   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless --disable-gpu \
#     --force-device-scale-factor=2 --window-size=W,H --screenshot=out.png file.svg
