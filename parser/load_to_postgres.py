from datetime import datetime, timezone
from pathlib import Path
import psycopg
from ms import protocol_pb2 as pb

DB_DSN = "postgresql://postgres:tsumo@localhost:5432/p_league_mahjong"
WINDS = ["East", "South", "West", "North"]
MELD_TYPES = {0: "CHI", 1: "PON", 2: "OPEN_KAN"}
KAN_TYPES = {2: "ADDED_KAN", 3: "CLOSED_KAN"}


def unwrap_records(bin_path: Path):
    raw = bin_path.read_bytes()
    payload = raw[3:] if raw[0] in (1, 2, 3) else raw

    outer = pb.Wrapper()
    outer.ParseFromString(payload)

    res = pb.ResGameRecord()
    res.ParseFromString(outer.data)

    inner = pb.Wrapper()
    inner.ParseFromString(res.data)

    details = pb.GameDetailRecords()
    details.ParseFromString(inner.data if inner.name else res.data)
    return res.head, details


def iter_game_events(details):
    if len(details.actions) > 0:
        for act_item in details.actions:
            if act_item.result:
                yield act_item.result
    else:
        for rec_bytes in details.records:
            yield rec_bytes


def ingest_replay(bin_path: Path, conn: psycopg.Connection):
    head, details = unwrap_records(bin_path)
    match_uuid = head.uuid
    ts = head.end_time or head.start_time or 0
    played_at = datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None)

    seat_to_account = {}
    with conn.cursor() as cur:
        # 1. Upsert players into dim_players
        for acc in head.accounts:
            seat_to_account[acc.seat] = acc.account_id
            cur.execute(
                """
                INSERT INTO dim_players (account_id, player_name)
                VALUES (%s, %s)
                ON CONFLICT (account_id) DO UPDATE SET player_name = EXCLUDED.player_name
                """,
                (acc.account_id, acc.nickname),
            )

        # 2. Upsert match summary rows into fact_matches
        sorted_results = sorted(head.result.players, key=lambda p: p.total_point, reverse=True)
        for rank_idx, p in enumerate(sorted_results, start=1):
            acc_id = seat_to_account.get(p.seat)
            if not acc_id:
                continue
            cur.execute(
                """
                INSERT INTO fact_matches (match_uuid, account_id, played_at, seat, raw_score, uma_score, placement)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (match_uuid, account_id) DO UPDATE SET
                    raw_score = EXCLUDED.raw_score,
                    uma_score = EXCLUDED.uma_score,
                    placement = EXCLUDED.placement
                """,
                (match_uuid, acc_id, played_at, p.seat, p.part_point_1, p.total_point / 1000.0, rank_idx),
            )

        # 3. Walk sequential hand, tile, riichi, meld, kan, and win records
        hand_index = 0
        current_hand_id = None
        turn_seq = 0
        last_discard_seat = None
        parsed_actions = 0

        for rec_bytes in iter_game_events(details):
            act = pb.Wrapper()
            act.ParseFromString(rec_bytes)
            msg_name = act.name.split(".")[-1]
            parsed_actions += 1

            if msg_name == "RecordNewRound":
                rnd = pb.RecordNewRound()
                rnd.ParseFromString(act.data)
                hand_index += 1
                turn_seq = 0
                last_discard_seat = None
                current_hand_id = f"{match_uuid}_H{hand_index:02d}"
                wind = WINDS[rnd.chang] if rnd.chang < len(WINDS) else "Unknown"
                cur.execute(
                    """
                    INSERT INTO fact_hands (hand_id, match_uuid, round_wind, round_number, honba, riichi_sticks)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (hand_id) DO NOTHING
                    """,
                    (current_hand_id, match_uuid, wind, rnd.ju + 1, rnd.ben, rnd.liqibang),
                )

            elif msg_name == "RecordDealTile" and current_hand_id:
                ev = pb.RecordDealTile()
                ev.ParseFromString(act.data)
                turn_seq += 1
                acc_id = seat_to_account.get(ev.seat)
                if acc_id:
                    cur.execute(
                        """
                        INSERT INTO fact_tile_events (hand_id, turn_seq, account_id, action_type, tile_code, is_tsumogiri)
                        VALUES (%s, %s, %s, 'DRAW', %s, FALSE)
                        ON CONFLICT DO NOTHING
                        """,
                        (current_hand_id, turn_seq, acc_id, ev.tile),
                    )

            elif msg_name == "RecordDiscardTile" and current_hand_id:
                ev = pb.RecordDiscardTile()
                ev.ParseFromString(act.data)
                turn_seq += 1
                last_discard_seat = ev.seat
                acc_id = seat_to_account.get(ev.seat)
                if acc_id:
                    cur.execute(
                        """
                        INSERT INTO fact_tile_events (hand_id, turn_seq, account_id, action_type, tile_code, is_tsumogiri)
                        VALUES (%s, %s, %s, 'DISCARD', %s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (current_hand_id, turn_seq, acc_id, ev.tile, bool(ev.moqie)),
                    )
                    if getattr(ev, "is_liqi", False) or getattr(ev, "is_wliqi", False):
                        turn_seq += 1
                        cur.execute(
                            """
                            INSERT INTO fact_tile_events (hand_id, turn_seq, account_id, action_type, tile_code, is_tsumogiri)
                            VALUES (%s, %s, %s, 'RIICHI', %s, %s)
                            ON CONFLICT DO NOTHING
                            """,
                            (current_hand_id, turn_seq, acc_id, ev.tile, bool(ev.moqie)),
                        )

            elif msg_name == "RecordChiPengGang" and current_hand_id:
                ev = pb.RecordChiPengGang()
                ev.ParseFromString(act.data)
                turn_seq += 1
                acc_id = seat_to_account.get(ev.seat)
                action_label = MELD_TYPES.get(ev.type, f"MELD_{ev.type}")
                tile_str = ",".join(ev.tiles) if ev.tiles else ""
                if acc_id:
                    cur.execute(
                        """
                        INSERT INTO fact_tile_events (hand_id, turn_seq, account_id, action_type, tile_code, is_tsumogiri)
                        VALUES (%s, %s, %s, %s, %s, FALSE)
                        ON CONFLICT DO NOTHING
                        """,
                        (current_hand_id, turn_seq, acc_id, action_label, tile_str),
                    )

            elif msg_name == "RecordAnGangAddGang" and current_hand_id:
                ev = pb.RecordAnGangAddGang()
                ev.ParseFromString(act.data)
                turn_seq += 1
                acc_id = seat_to_account.get(ev.seat)
                action_label = KAN_TYPES.get(ev.type, f"KAN_{ev.type}")
                if acc_id:
                    cur.execute(
                        """
                        INSERT INTO fact_tile_events (hand_id, turn_seq, account_id, action_type, tile_code, is_tsumogiri)
                        VALUES (%s, %s, %s, %s, %s, FALSE)
                        ON CONFLICT DO NOTHING
                        """,
                        (current_hand_id, turn_seq, acc_id, action_label, ev.tiles),
                    )

            elif msg_name == "RecordHule" and current_hand_id:
                ev = pb.RecordHule()
                ev.ParseFromString(act.data)
                for hule in ev.hules:
                    winner_id = seat_to_account.get(hule.seat)
                    if not winner_id:
                        continue
                    outcome = "TSUMO" if hule.zimo else "RON"
                    loser_id = None if hule.zimo else seat_to_account.get(last_discard_seat)
                    pts = hule.point_rong if hule.point_rong else hule.point_zimo_qin
                    cur.execute(
                        """
                        UPDATE fact_hands
                        SET outcome_type = %s,
                            winner_account_id = %s,
                            loser_account_id = %s,
                            han = %s,
                            fu = %s,
                            points_delta = %s
                        WHERE hand_id = %s
                        """,
                        (outcome, winner_id, loser_id, hule.count, hule.fu, pts, current_hand_id),
                    )
                    for fan in hule.fans:
                        cur.execute(
                            """
                            INSERT INTO fact_yaku_events (hand_id, winner_account_id, yaku_id, yaku_name, han_value, is_open)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT DO NOTHING
                            """,
                            (current_hand_id, winner_id, fan.id, fan.name, fan.val, bool(hule.ming)),
                        )

            elif msg_name == "RecordNoTile" and current_hand_id:
                cur.execute(
                    "UPDATE fact_hands SET outcome_type = 'EXHAUSTIVE_DRAW' WHERE hand_id = %s",
                    (current_hand_id,),
                )

    conn.commit()
    print(f"[LOADED] {bin_path.name} -> match_uuid={match_uuid} ({hand_index} hands, {parsed_actions} actions)")


if __name__ == "__main__":
    with psycopg.connect(DB_DSN) as conn:
        for f in sorted(Path("raw_replays").glob("*.bin")):
            ingest_replay(f, conn)
