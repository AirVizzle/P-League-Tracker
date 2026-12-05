-- ============================================================================
-- P LEAGUE MAHJONG — DATABASE SCHEMA & ANALYTICS QUERY LIBRARY
-- ============================================================================
-- NOTE: Schema DDL is commented out so you can safely highlight and run any
-- SELECT query below without hitting "relation already exists" errors.
-- ============================================================================

/*
CREATE TABLE dim_players (
    account_id BIGINT PRIMARY KEY,
    player_name VARCHAR(100) NOT NULL,
    division VARCHAR(50)
);

CREATE TABLE fact_matches (
    match_uuid VARCHAR(64) NOT NULL,
    account_id BIGINT NOT NULL REFERENCES dim_players(account_id),
    played_at TIMESTAMP NOT NULL,
    season VARCHAR(32),
    seat INT,
    raw_score INT,
    uma_score NUMERIC(6,1),
    placement INT,
    PRIMARY KEY (match_uuid, account_id)
);

CREATE TABLE fact_hands (
    hand_id VARCHAR(80) PRIMARY KEY,
    match_uuid VARCHAR(64) NOT NULL,
    round_wind VARCHAR(10),
    round_number INT,
    honba INT,
    riichi_sticks INT,
    outcome_type VARCHAR(20),
    winner_account_id BIGINT,
    loser_account_id BIGINT REFERENCES dim_players(account_id),
    han INT,
    fu INT,
    points_delta INT
);

CREATE TABLE fact_tile_events (
    event_id BIGSERIAL PRIMARY KEY,
    hand_id VARCHAR(80) NOT NULL REFERENCES fact_hands(hand_id),
    turn_seq INT NOT NULL,
    account_id BIGINT NOT NULL REFERENCES dim_players(account_id),
    action_type VARCHAR(20) NOT NULL,
    tile_code VARCHAR(32) NOT NULL,
    is_tsumogiri BOOLEAN DEFAULT FALSE,
    UNIQUE (hand_id, turn_seq, account_id, action_type, tile_code)
);

CREATE TABLE fact_yaku_events (
    hand_id VARCHAR(80) NOT NULL REFERENCES fact_hands(hand_id),
    winner_account_id BIGINT NOT NULL REFERENCES dim_players(account_id),
    yaku_id INT NOT NULL,
    yaku_name VARCHAR(64) NOT NULL,
    han_value INT NOT NULL,
    is_open BOOLEAN DEFAULT FALSE,
    PRIMARY KEY (hand_id, winner_account_id, yaku_id)
);

CREATE INDEX idx_fact_matches_uuid ON fact_matches(match_uuid);
CREATE INDEX idx_fact_hands_match_uuid ON fact_hands(match_uuid);
CREATE INDEX idx_tile_events_hand_player ON fact_tile_events(hand_id, account_id);
CREATE INDEX idx_tile_events_action_tile ON fact_tile_events(action_type, tile_code);
CREATE INDEX idx_yaku_events_winner ON fact_yaku_events(winner_account_id, yaku_name);
*/


-- ============================================================================
-- SECTION 1: DATA HEALTH & EVENT COUNTS
-- ============================================================================

-- 1.1 Total row counts across all 5 tables (quick sanity check after loading replays)
SELECT 'dim_players' AS table_name, COUNT(*) AS row_count FROM dim_players
UNION ALL
SELECT 'fact_matches', COUNT(*) FROM fact_matches
UNION ALL
SELECT 'fact_hands', COUNT(*) FROM fact_hands
UNION ALL
SELECT 'fact_tile_events', COUNT(*) FROM fact_tile_events
UNION ALL
SELECT 'fact_yaku_events', COUNT(*) FROM fact_yaku_events;

-- 1.2 Breakdown of all tile/action event types (DRAW, DISCARD, RIICHI, CHI, PON, KANs)
SELECT action_type, COUNT(*) AS event_count
FROM fact_tile_events
GROUP BY action_type
ORDER BY event_count DESC;


-- ============================================================================
-- SECTION 2: MATCH STANDINGS & LEADERBOARD METRICS
-- ============================================================================

-- 2.1 Match results summary (placements, raw scores, and Uma per match)
SELECT m.played_at, m.match_uuid, m.placement, p.player_name, m.raw_score, m.uma_score
FROM fact_matches m
JOIN dim_players p ON m.account_id = p.account_id
ORDER BY m.played_at DESC, m.match_uuid, m.placement;

-- 2.2 Overall player standings (games played, total Uma, average placement, top-2 rate)
SELECT
    p.player_name,
    COUNT(m.match_uuid) AS games_played,
    SUM(m.uma_score) AS total_uma,
    ROUND(AVG(m.placement), 2) AS avg_placement,
    ROUND(100.0 * COUNT(*) FILTER (WHERE m.placement = 1) / COUNT(*), 1) AS first_place_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE m.placement <= 2) / COUNT(*), 1) AS top_two_pct
FROM fact_matches m
JOIN dim_players p ON m.account_id = p.account_id
GROUP BY p.account_id, p.player_name
ORDER BY total_uma DESC;


-- ============================================================================
-- SECTION 3: HAND OUTCOMES, DEAL-INS & SCORING
-- ============================================================================

-- 3.1 All winning hands (Ron & Tsumo) with winner, deal-in loser, Han, Fu, and points
SELECT
    h.hand_id,
    h.round_wind || ' ' || h.round_number AS round_label,
    h.outcome_type,
    pw.player_name AS winner,
    pl.player_name AS loser,
    h.han,
    h.fu,
    h.points_delta
FROM fact_hands h
LEFT JOIN dim_players pw ON h.winner_account_id = pw.account_id
LEFT JOIN dim_players pl ON h.loser_account_id = pl.account_id
WHERE h.outcome_type IN ('RON', 'TSUMO')
ORDER BY h.hand_id;

-- 3.2 Exhaustive draws (Ryuukyoku) with Honba and Riichi stick counts
SELECT
    h.hand_id,
    h.round_wind || ' ' || h.round_number AS round_label,
    h.honba,
    h.riichi_sticks,
    h.outcome_type
FROM fact_hands h
WHERE h.outcome_type = 'EXHAUSTIVE_DRAW'
ORDER BY h.hand_id;

-- 3.3 Player win rate & deal-in rate across all played hands
WITH player_hands AS (
    SELECT m.account_id, p.player_name, h.hand_id, h.outcome_type, h.winner_account_id, h.loser_account_id
    FROM fact_matches m
    JOIN dim_players p ON m.account_id = p.account_id
    JOIN fact_hands h ON m.match_uuid = h.match_uuid
)
SELECT
    player_name,
    COUNT(*) AS hands_played,
    COUNT(*) FILTER (WHERE winner_account_id = account_id) AS wins,
    ROUND(100.0 * COUNT(*) FILTER (WHERE winner_account_id = account_id) / COUNT(*), 1) AS win_rate_pct,
    COUNT(*) FILTER (WHERE loser_account_id = account_id) AS deal_ins,
    ROUND(100.0 * COUNT(*) FILTER (WHERE loser_account_id = account_id) / COUNT(*), 1) AS deal_in_rate_pct
FROM player_hands
GROUP BY account_id, player_name
ORDER BY win_rate_pct DESC;


-- ============================================================================
-- SECTION 4: RIICHI, OPEN MELDS & KAN TRACKING
-- ============================================================================

-- 4.1 Individual Riichi declarations with player name, hand, and Riichi discard tile
SELECT t.hand_id, t.turn_seq, p.player_name, t.action_type, t.tile_code, t.is_tsumogiri
FROM fact_tile_events t
JOIN dim_players p ON t.account_id = p.account_id
WHERE t.action_type = 'RIICHI'
ORDER BY t.hand_id, t.turn_seq;

-- 4.2 Open melds & Kans only (CHI, PON, OPEN_KAN, ADDED_KAN, CLOSED_KAN)
SELECT t.hand_id, t.turn_seq, p.player_name, t.action_type, t.tile_code
FROM fact_tile_events t
JOIN dim_players p ON t.account_id = p.account_id
WHERE t.action_type IN ('CHI', 'PON', 'OPEN_KAN', 'ADDED_KAN', 'CLOSED_KAN')
ORDER BY t.hand_id, t.turn_seq;

-- 4.3 Combined chronological log of all Riichi declarations, melds, and Kans
SELECT t.hand_id, t.turn_seq, p.player_name, t.action_type, t.tile_code
FROM fact_tile_events t
JOIN dim_players p ON t.account_id = p.account_id
WHERE t.action_type IN ('RIICHI', 'CHI', 'PON', 'OPEN_KAN', 'ADDED_KAN', 'CLOSED_KAN')
ORDER BY t.hand_id, t.turn_seq;

-- 4.4 Player Riichi rate & open-hand call rate (% of hands where player called or declared Riichi)
WITH player_hands AS (
    SELECT m.account_id, p.player_name, h.hand_id
    FROM fact_matches m
    JOIN dim_players p ON m.account_id = p.account_id
    JOIN fact_hands h ON m.match_uuid = h.match_uuid
)
SELECT
    ph.player_name,
    COUNT(DISTINCT ph.hand_id) AS hands_played,
    COUNT(DISTINCT t.hand_id) FILTER (WHERE t.action_type = 'RIICHI') AS riichi_hands,
    ROUND(100.0 * COUNT(DISTINCT t.hand_id) FILTER (WHERE t.action_type = 'RIICHI') / COUNT(DISTINCT ph.hand_id), 1) AS riichi_rate_pct,
    COUNT(DISTINCT t.hand_id) FILTER (WHERE t.action_type IN ('CHI', 'PON', 'OPEN_KAN')) AS open_call_hands,
    ROUND(100.0 * COUNT(DISTINCT t.hand_id) FILTER (WHERE t.action_type IN ('CHI', 'PON', 'OPEN_KAN')) / COUNT(DISTINCT ph.hand_id), 1) AS call_rate_pct
FROM player_hands ph
LEFT JOIN fact_tile_events t
    ON ph.hand_id = t.hand_id AND ph.account_id = t.account_id
GROUP BY ph.account_id, ph.player_name
ORDER BY riichi_rate_pct DESC;


-- ============================================================================
-- SECTION 5: YAKU & TILE TENDENCIES
-- ============================================================================

-- 5.1 Most frequently scored Yaku across all winning hands
SELECT
    yaku_name,
    COUNT(*) AS times_scored,
    SUM(han_value) AS total_han,
    COUNT(*) FILTER (WHERE is_open = FALSE) AS closed_count,
    COUNT(*) FILTER (WHERE is_open = TRUE) AS open_count
FROM fact_yaku_events
GROUP BY yaku_name
ORDER BY times_scored DESC, total_han DESC;

-- 5.2 Tsumogiri rate by player (% of discards dropped immediately on draw)
SELECT
    p.player_name,
    COUNT(*) AS total_discards,
    COUNT(*) FILTER (WHERE t.is_tsumogiri = TRUE) AS tsumogiri_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE t.is_tsumogiri = TRUE) / COUNT(*), 1) AS tsumogiri_pct
FROM fact_tile_events t
JOIN dim_players p ON t.account_id = p.account_id
WHERE t.action_type = 'DISCARD'
GROUP BY p.account_id, p.player_name
ORDER BY tsumogiri_pct DESC;
