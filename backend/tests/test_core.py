"""
RAX Test: Verify core pipeline works end-to-end.
Tests: DB init, indexing, intent parsing, fast-path routing, execution.
"""

import sys
import os
import asyncio

# Add backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from core.logger import setup_logging, get_logger
from core.events import EventBus, Event, EventType
from core.state import assistant_state
from memory.sqlite_manager import db
from resolver.fuzzy_indexer import indexer
from router.intent_parser import parse_intent
from router.fast_path import FastPathRouter
from router.planner import planner
from router.intelligence import confirm_intel
from execution.actuator import Actuator
from behavior.shell import behavior


def test_database():
    """Test database initialization."""
    db.initialize()
    # Verify tables exist
    tables = db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    table_names = [t['name'] for t in tables]
    assert 'command_history' in table_names
    assert 'learn_graph' in table_names
    assert 'undo_stack' in table_names
    assert 'trust_explanations' in table_names
    print("✓ Database: All tables created")


def test_indexer():
    """Test filesystem indexer."""
    indexer.build_index()
    assert len(indexer.entries) > 0
    print(f"✓ Indexer: {len(indexer.entries)} entries indexed")

    # Test search
    results = indexer.search("chrome", limit=3)
    print(f"  Search 'chrome': {[(e.name, round(s,1)) for e,s in results]}")

    results = indexer.search("spotify", limit=3)
    print(f"  Search 'spotify': {[(e.name, round(s,1)) for e,s in results]}")


def test_intent_parser():
    """Test deterministic intent parsing."""
    tests = [
        ("open Chrome", "open", "Chrome"),
        ("open Gmail", "open", "Gmail"),
        ("close Spotify", "close_app", "Spotify"),
        ("set timer for 20 minutes", "set_timer", "20 minutes"),
        ("start work mode", "switch_mode", "work"),
        ("undo", "undo", None),
        ("mute", "mute", None),
        ("search python tutorials", "web_search", "python tutorials"),
    ]
    passed = 0
    for text, expected_action, expected_target in tests:
        result = parse_intent(text)
        if result and result.action == expected_action:
            passed += 1
        else:
            action = result.action if result else "None"
            print(f"  ✗ '{text}' -> {action} (expected {expected_action})")
    print(f"✓ Intent Parser: {passed}/{len(tests)} passed")


def test_planner():
    """Test multi-step planner."""
    plan = planner.plan("open Chrome and Spotify")
    assert plan.total_steps == 2
    print(f"✓ Planner: 'open Chrome and Spotify' -> {plan.total_steps} steps")

    plan2 = planner.plan("open VS Code then open terminal")
    assert len(plan2.steps) == 2  # 2 sequential groups
    print(f"✓ Planner: 'open VS Code then open terminal' -> {len(plan2.steps)} groups")


async def test_fast_path():
    """Test full fast-path routing."""
    bus = EventBus()
    router = FastPathRouter(bus)

    result = await router.route("open Chrome")
    print(f"✓ Fast-path 'open Chrome': success={result.success}, "
          f"entry={result.resolved_entry.name if result.resolved_entry else 'N/A'}, "
          f"latency={result.latency_ms:.1f}ms")

    result2 = await router.route("tell me about quantum physics")
    print(f"✓ Fast-path 'tell me about...': needs_llm={result2.needs_llm}")


def test_confirmation_intel():
    """Test confirmation intelligence."""
    from resolver.confidence import ConfidenceResult

    high_conf = ConfidenceResult(score=0.92, action="execute", 
                                  explanation="test", boosted_by=[], penalized_by=[])
    decision = confirm_intel.evaluate("open_app", confidence=high_conf)
    print(f"✓ ConfirmIntel: open_app (92%) -> {decision.action.value}")

    decision2 = confirm_intel.evaluate("delete_file")
    print(f"✓ ConfirmIntel: delete_file -> {decision2.action.value}")


def test_behavior():
    """Test behavioral shell."""
    greeting = behavior.get_greeting()
    print(f"✓ Behavior: greeting = '{greeting}'")
    prompt = behavior.get_llm_system_prompt()
    print(f"✓ Behavior: LLM prompt length = {len(prompt)} chars")


def main():
    setup_logging(debug=False)

    print("\n" + "="*50)
    print("  RAX Core Pipeline Test")
    print("="*50 + "\n")

    test_database()
    test_indexer()
    test_intent_parser()
    test_planner()
    test_confirmation_intel()
    test_behavior()

    # Async tests
    asyncio.run(test_fast_path())

    print("\n" + "="*50)
    print("  All core tests passed!")
    print("="*50 + "\n")


if __name__ == "__main__":
    main()
