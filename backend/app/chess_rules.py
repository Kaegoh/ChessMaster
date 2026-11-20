import chess

STANDARD_START = chess.STARTING_FEN


def speed_sql(alias: str) -> str:
    # Lichess speed rule, the single definition used by filters and output
    # Estimated seconds = base + 40 x increment; ultrabullet counts as bullet
    est = f'({alias}.base_seconds + 40 * {alias}.increment_seconds)'
    return (
        f"CASE WHEN {alias}.base_seconds IS NULL THEN NULL "
        f"WHEN {est} < 180 THEN 'bullet' "
        f"WHEN {est} < 480 THEN 'blitz' "
        f"WHEN {est} < 1500 THEN 'rapid' "
        f"ELSE 'classical' END"
    )


def final_position(initial_fen: str, last_move: dict | None) -> tuple[str, bool]:
    # Board after the last move, rebuilt from the stored position before it
    if last_move is None:
        board = chess.Board(initial_fen)
    else:
        board = chess.Board(last_move['position_before'] + ' 0 1')
        board.push_uci(last_move['uci'])
    return board.board_fen(), board.is_checkmate()


def ended_by(result: str, termination: str | None, is_mate: bool | None) -> str:
    # Card label; resignation is the remaining decisive Normal ending
    if result == '1/2-1/2':
        return 'draw'
    if result == '*':
        return 'other'
    if is_mate:
        return 'checkmate'
    if termination == 'Time forfeit':
        return 'time'
    if termination == 'Normal' and is_mate is False:
        return 'resignation'
    return 'other'
