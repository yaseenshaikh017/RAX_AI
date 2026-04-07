"""RAX Bug Fix Regression Test — Full Suite"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.environ['RAX_DEBUG'] = 'false'

from core.logger import setup_logging
setup_logging(debug=False)
from memory.sqlite_manager import db
db.initialize()

from router.intent_parser import parse_intent, APP_ALIASES
from core.permissions import get_policy
from router.intelligence import confirm_intel
from resolver.confidence import ConfidenceResult
from router.fallback import try_local_fallback

all_pass = True
total = 0
failed_list = []

def check(name, condition):
    global all_pass, total
    total += 1
    if condition:
        print(f"  ✓ {name}")
    else:
        print(f"  ✗ {name}")
        all_pass = False
        failed_list.append(name)

print()
print("=" * 65)
print("  RAX FULL REGRESSION TEST — ALL 4 BUG FIXES")
print("=" * 65)

# ═══════════════════════════════════════════════════════════════════
# BUG 1: APP INTENTS vs FILE/FOLDER MATCHES
# ═══════════════════════════════════════════════════════════════════
print("\n── BUG 1: App resolution with type hints ──")

# Test: type hint extraction
intent = parse_intent("open vs code application")
check("'open vs code application': action=open", intent and intent.action == "open")
check("'open vs code application': target='vs code'", intent and intent.target == "vs code")
check("'open vs code application': hint=app", intent and intent.target_type_hint == "app")

intent = parse_intent("open spotify application")
check("'open spotify application': target='spotify'", intent and intent.target == "spotify")
check("'open spotify application': hint=app", intent and intent.target_type_hint == "app")

intent = parse_intent("open chrome browser")
check("'open chrome browser': target='chrome'", intent and intent.target == "chrome")
check("'open chrome browser': hint=app", intent and intent.target_type_hint == "app")

intent = parse_intent("open my downloads folder")
check("'open my downloads folder': hint=folder", intent and intent.target_type_hint == "folder")

# Test: APP_ALIASES exist for key apps
check("Alias: 'vs code' in APP_ALIASES", "vs code" in APP_ALIASES)
check("Alias: 'vscode' in APP_ALIASES", "vscode" in APP_ALIASES)
check("Alias: 'chrome' in APP_ALIASES", "chrome" in APP_ALIASES)
check("Alias: 'spotify' in APP_ALIASES", "spotify" in APP_ALIASES)
check("Alias vs code -> Visual Studio Code", APP_ALIASES.get("vs code") == "Visual Studio Code")

# Test: 'open vs code' still parses correctly (no hint, but alias will resolve)
intent = parse_intent("open vs code")
check("'open vs code': action=open, target='vs code'", intent and intent.action == "open" and intent.target == "vs code")

# Test: 'open visual studio code' parses correctly
intent = parse_intent("open visual studio code")
check("'open visual studio code': target='visual studio code'", intent and intent.target == "visual studio code")

# ═══════════════════════════════════════════════════════════════════
# BUG 2: MODE COMMANDS vs OPEN COMMANDS
# ═══════════════════════════════════════════════════════════════════
print("\n── BUG 2: Mode switching not confused with open ──")

mode_tests = [
    ("start work mode", "switch_mode", "work"),
    ("switch to study mode", "switch_mode", "study"),
    ("enable work mode", "switch_mode", "work"),
    ("turn on night mode", "switch_mode", "night"),
    ("activate privacy mode", "switch_mode", "privacy"),
    ("go into silent mode", "switch_mode", "silent"),
    ("enter night mode", "switch_mode", "night"),
]
for text, expected_action, expected_target in mode_tests:
    intent = parse_intent(text)
    action_ok = intent and intent.action == expected_action
    target_ok = intent and intent.target and intent.target.lower() == expected_target
    check(f"'{text}' -> {expected_action}({expected_target})", action_ok and target_ok)

# Verify open still works after mode pattern change
intent = parse_intent("open Chrome")
check("'open Chrome' still works", intent and intent.action == "open" and intent.target == "Chrome")

intent = parse_intent("launch Spotify")
check("'launch Spotify' still works", intent and intent.action == "open" and intent.target == "Spotify")

# ═══════════════════════════════════════════════════════════════════
# BUG 3: CONVERSATIONAL FALLBACK ROBUSTNESS
# ═══════════════════════════════════════════════════════════════════
print("\n── BUG 3: Fallback normalization and robustness ──")

# Basic matches
basic_tests = [
    ("Hi", True),
    ("Hello", True),
    ("Hey", True),
    ("What is your name?", True),
    ("Who are you?", True),
    ("What can you do?", True),
    ("Help", True),
    ("Ok", True),
    ("Thanks", True),
    ("Are you working?", True),
    ("How are you?", True),
    ("Bye", True),
]
for text, should_match in basic_tests:
    result = try_local_fallback(text)
    check(f"Fallback '{text}' -> matched={result is not None}", (result is not None) == should_match)

# Noisy / compound inputs
noisy_tests = [
    ("Hi, what is your name?", True),
    ("Hi, WWhat is your name?", True),
    ("hiii", True),
    ("helllo", True),
    ("HELP", True),
    ("thanks!!!", True),
    ("ok.", True),
    ("What can you process?", True),
]
for text, should_match in noisy_tests:
    result = try_local_fallback(text)
    check(f"Fallback noisy '{text}' -> matched={result is not None}", (result is not None) == should_match)

# Should NOT match
no_match = [
    ("Tell me about quantum physics", False),
    ("Please optimize my webpack config", False),
]
for text, should_match in no_match:
    result = try_local_fallback(text)
    check(f"Fallback '{text}' -> None", (result is not None) == should_match)

# ═══════════════════════════════════════════════════════════════════
# BUG 4: PLAY/MEDIA INTENT
# ═══════════════════════════════════════════════════════════════════
print("\n── BUG 4: Media/play intent routing ──")

intent = parse_intent("play music on Spotify")
check("'play music on Spotify': action=play_media", intent and intent.action == "play_media")
check("'play music on Spotify': target='music'", intent and intent.target == "music")
check("'play music on Spotify': modifier media_app=Spotify",
      intent and intent.modifiers.get("media_app") == "Spotify")

intent = parse_intent("play spotify")
check("'play spotify': action=play_media", intent and intent.action == "play_media")

# Permission check
policy = get_policy("play_media")
check("play_media permission = AUTO", policy.level.name == "AUTO")

# Fallback for media phrases
result = try_local_fallback("play some jazz music")
check("Fallback 'play some jazz music' responds gracefully", result is not None)

# ═══════════════════════════════════════════════════════════════════
# SAFETY REGRESSION CHECKS
# ═══════════════════════════════════════════════════════════════════
print("\n── Safety regression checks ──")

dangerous = ["delete_file", "shell_command", "kill_process", "shutdown"]
for action in dangerous:
    decision = confirm_intel.evaluate(action)
    check(f"{action} -> hard_block", decision.action.value == "hard_block")

# Unknown actions still strict
policy = get_policy("totally_unknown_action")
check("Unknown action -> STRICT", policy.level.name == "STRICT")

# Open commands still work
high_conf = ConfidenceResult(
    score=0.95, action="execute",
    explanation="test", boosted_by=[], penalized_by=[],
)
decision = confirm_intel.evaluate("open", confidence=high_conf)
check("open@95% -> NOT blocked", decision.action.value != "hard_block")

# ═══════════════════════════════════════════════════════════════════
# RESULTS
# ═══════════════════════════════════════════════════════════════════
print()
print("=" * 65)
if all_pass:
    print(f"  ✅ ALL {total} TESTS PASSED — NO REGRESSIONS")
else:
    print(f"  ❌ {len(failed_list)} of {total} TESTS FAILED:")
    for f in failed_list:
        print(f"     • {f}")
print("=" * 65)
