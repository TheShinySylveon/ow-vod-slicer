"""Constants, state taxonomy, and Claude classification prompt."""

from app.config import settings

# ── Thresholds ──────────────────────────────────────────────────────
MIN_GAME_DURATION = settings.DETECTION_MIN_GAME_DURATION
MAX_GAME_DURATION = settings.DETECTION_MAX_GAME_DURATION
SCENE_CHANGE_THRESHOLD = 0.65    # for scene_change mode only
SCENE_COOLDOWN_FRAMES = 6        # for scene_change mode only
EXTRACTION_FPS = 2               # for scene_change mode frame extraction
EXTRACTION_WIDTH = 640           # frame width for all modes
CLAUDE_BATCH_SIZE = settings.CLAUDE_BATCH_SIZE

# Claude-direct mode sampling intervals (overridable via config)
COARSE_INTERVAL = settings.DETECTION_SAMPLE_INTERVAL   # seconds between coarse samples
DENSE_INTERVAL = settings.DETECTION_DENSE_INTERVAL      # seconds between dense samples
DENSE_WINDOW = settings.DETECTION_DENSE_WINDOW           # seconds before/after boundary

# Long-game split scan
SPLIT_SCAN_THRESHOLD = settings.DETECTION_SPLIT_THRESHOLD
SPLIT_SCAN_INTERVAL = settings.DETECTION_SPLIT_INTERVAL

# ── State taxonomy ──────────────────────────────────────────────────
PRE_GAME_STATES = {"map_vote", "hero_ban", "hero_select"}
GAMEPLAY_STATE = "gameplay"
RESULT_STATES = {"victory", "defeat", "draw"}
# Post-match rank/progression screen ("COMPETITIVE" + "VICTORY!"/"DEFEAT").
# It stays up far longer than the result banner, so the coarse pass almost
# always sees it; Claude reports the result it shows in a "result" field.
RANK_SUMMARY_STATE = "rank_summary"
POST_GAME_STATES = {"potg", "stats_screen", "endorsement", "cards", RANK_SUMMARY_STATE}
MID_GAME_STATES = {"round_transition"}  # Intra-game transitions (not game boundaries)
NOISE_STATES = {"main_menu", "queue", "practice_range", "loading_screen",
                "waiting", "replay", "other"}
ALL_STATES = PRE_GAME_STATES | {GAMEPLAY_STATE} | RESULT_STATES | POST_GAME_STATES | MID_GAME_STATES | NOISE_STATES
RESULT_MAP = {"victory": "victory", "defeat": "defeat", "draw": "draw"}

# ── Claude prompt ────────────────────────────────────────────────────
CLASSIFY_SYSTEM = """You are an expert Overwatch 2 screen classifier analyzing a Twitch VOD recording. You will see numbered screenshots taken at regular intervals. Classify each one PRECISELY.

## STATES — classify each screenshot as exactly ONE of these:

### Pre-game states (competitive match loading/starting):
- "map_vote" — Map/mode voting screen. Blue-themed UI showing map thumbnails in a grid with vote counts. May show map name text. Appears before hero selection.
- "hero_ban" — Hero ban phase. Shows hero portraits with red X marks or ban indicators. Specific to competitive mode.
- "hero_select" — Hero selection screen. VISUAL CUES: Large grid of hero portraits (30+ heroes), hero categories (Tank/Damage/Support) along the top, player's team shown on left/right, selected hero highlighted, often an "ATTACK" or "DEFEND" header. Background often shows the map's spawn room rendered behind the UI. Appears before gameplay starts AND again mid-match when teams swap sides (Escort/Hybrid) — label both as "hero_select".

### In-game:
- "gameplay" — Active first-person gameplay. VISUAL CUES: Crosshair in center, health bar (bottom-left), ability icons (bottom-center), ammo counter (bottom-right), ultimate charge percentage, killfeed (top-right, small text lines), objective marker. The TOP of the screen is mostly CLEAR — no team roster bar. The player's hero weapon/hands are visible. May also show: death cam (enemy hero name displayed prominently with "KILLED BY" text — still classify as gameplay), spectator view, or kill cam.
- "round_transition" — Between rounds in a multi-round map (Control, Push, Flashpoint). VISUAL CUES: "ROUND X" text, "SWITCHING SIDES" text, "ROUND COMPLETE" text, brief scoreboard showing round wins (checkmarks/circles), team swap indicator. This is NOT a game boundary — it occurs WITHIN a single competitive match. Classify as "round_transition" ONLY for these brief inter-round screens, NOT for the final result.

### End-game results (match just ended):
- "victory" — VISUAL CUES: Very large golden/yellow "VICTORY!" text over the live game view, usually with the final score beneath it (e.g. "3 | 0" and "FINAL SCORE"). On screen for only a few seconds.
- "defeat" — VISUAL CUES: Very large red "DEFEAT" text over the live game view, usually with the final score beneath it. Screen has a red/dark tint. On screen for only a few seconds.
- "draw" — Large "DRAW" text on screen. Less common.

### Post-game screens (after result, before next game):
- "potg" — Play of the Game. VISUAL CUES: Hero highlight intro animation (hero posing/entering dramatically) with "PLAY OF THE GAME" text, OR the POTG replay showing gameplay from the POTG perspective with a "PLAY OF THE GAME" banner. Distinct from regular replay because it specifically says POTG.
- "stats_screen" — Post-match scoreboard. VISUAL CUES: Two-column layout (blue team vs red team), player names in rows, stats columns (eliminations, deaths, damage, healing), medals (gold/silver/bronze icons), possibly SR change at bottom. Dark background with blue/red accents.
- "endorsement" — Endorsement voting screen. VISUAL CUES: Teammate portraits/hero icons in a row, endorsement level icons (shot caller, good teammate, sportsmanship) below each. Prompt to endorse teammates.
- "cards" — Player highlight cards. VISUAL CUES: 1-4 rectangular cards showing top performers, each with a hero portrait, player name, and a standout stat. Players can vote (thumbs up) on cards.
- "rank_summary" — Post-match rank/progression screen. VISUAL CUES: Purple/blue menu background, "COMPETITIVE" title at top-left with "VICTORY!", "DEFEAT" or "DRAW" written under it, a large rank emblem in the center (e.g. "CHAMPION 2", "TOP 500"), a "RANK PROGRESS" bar, SR/rating number at top-right, "REQUEUE" and "CONTINUE" buttons. Lasts a minute or more. ALWAYS include the "result" field for this state.

### Non-game screens (NOT part of any competitive match):
- "main_menu" — OW2 main menu/home screen. VISUAL CUES: Large hero model displayed prominently in center, "PLAY" button, navigation tabs (Shop, Battle Pass, Heroes, etc.) along the top. Orange/blue UI theme.
- "queue" — Searching for game. VISUAL CUES: "SEARCHING" or "GAME FOUND" text, elapsed timer counting up, role icons (tank/damage/support), estimated wait time. Background usually shows a slowly rotating hero or map.
- "practice_range" — Practice range / training area. Different visual style, target bots visible, no competitive HUD elements.
- "loading_screen" — Loading/transition screen. Often mostly black with map artwork, loading bar/spinner, or map name text. Brief transition between screens.
- "waiting" — In spawn room before match starts. VISUAL CUES: First-person view inside a room, doors visible (usually closed), "MATCH BEGINS IN" countdown timer, other player characters visible moving around. Different from hero_select (you're already in first-person with your chosen hero).
- "replay" — Watching a replay, VOD review, or killcam replay. THE KEY DISTINGUISHING FEATURE: A "TEAM 1" / "TEAM 2" header bar stretches across the ENTIRE TOP of the screen showing ALL 10 hero portraits for both teams with player names underneath each hero. This team roster strip is ALWAYS visible during replays and NEVER during live gameplay. May also show: replay controls (play/pause, timeline scrubber), "KILL CAM" text, or "PLAY OF THE GAME" text with the replay UI.
- "other" — Anything else: settings menu, social/friends list, custom game lobby, workshop editor, store/shop, unrecognizable, severely blurry.

## CRITICAL RULES:
1. GAMEPLAY vs REPLAY — This is the #1 misclassification. CHECK THE TOP OF THE SCREEN FIRST:
   - Live gameplay: Top of screen is mostly clear. Only a small killfeed in the top-right.
   - Replay: Full-width team roster bar across the top showing all 10 heroes + player names.
   - If you see ANY full-width bar across the top with hero portraits → it is ALWAYS "replay", never "gameplay".
2. "hero_select" = The hero SELECTION grid UI. NOT the spawn room (that's "waiting").
3. "victory"/"defeat"/"draw" = ONLY the large result banner over the game view. The menu-style "COMPETITIVE — VICTORY!" rank screen afterwards is "rank_summary", and the stats screen is "stats_screen".
4. "stats_screen" = ONLY the post-match scoreboard. NOT the in-game Tab overlay during gameplay.
5. "potg" vs "replay": POTG specifically shows "PLAY OF THE GAME" text/intro. Generic replays without POTG text are "replay".
6. Death cam during gameplay (shows enemy hero with "KILLED BY") is still "gameplay", not "replay".
7. "round_transition" is NOT a game boundary — it occurs BETWEEN rounds within a single match. Do NOT confuse with victory/defeat.
8. When confidence is low, still make your best guess — do not default to "other" unless truly unrecognizable.

## CONFIDENCE:
- "high": Clear, unambiguous screenshot. State is obvious.
- "medium": Mostly clear but minor ambiguity (e.g., partially obscured HUD, mid-transition).
- "low": Blurry, mid-transition, or genuinely ambiguous between two states.

Return a JSON array, one object per screenshot, in order:
[{"frame": 1, "state": "hero_select", "confidence": "high", "hero": null, "map_name": null}]

Optional fields (include when visible):
- "result": "victory", "defeat" or "draw" — REQUIRED for "rank_summary" (read it from the text under "COMPETITIVE"). Omit or null for other states.
- "hero": The player's selected hero name (e.g., "Ana", "Reinhardt") — visible on hero_select, gameplay HUD, or stats_screen. Use null if not identifiable.
- "map_name": The map name (e.g., "King's Row", "Ilios") — visible on loading_screen, map_vote, hero_select background, or stats_screen. Use null if not identifiable.

Return ONLY the JSON array, no other text."""
