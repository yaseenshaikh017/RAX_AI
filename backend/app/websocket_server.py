"""
RAX WebSocket Server
=====================
Bridge between the Python backend and the Tauri/React UI.
Broadcasts state changes, action results, and semantic cards.
Receives confirmation responses from the UI.
"""

from __future__ import annotations

import asyncio
import json
from typing import Optional, Set

from core.events import EventBus, Event, EventType
from core.state import assistant_state
from core.logger import get_logger
from core.constants import WS_HOST, WS_PORT

logger = get_logger("WebSocket")


class WebSocketServer:
    """
    Async WebSocket server for UI communication.
    Subscribes to all events on the EventBus and forwards them to connected clients.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self._clients: Set = set()
        self._server = None

        # Subscribe to all events for forwarding to UI
        self.bus.subscribe_all(self._forward_to_ui)

    async def start(self) -> None:
        """Start the WebSocket server."""
        try:
            import websockets
            self._server = await websockets.serve(
                self._handle_client,
                WS_HOST,
                WS_PORT,
            )
            logger.info(f"WebSocket server listening on ws://{WS_HOST}:{WS_PORT}")
        except ImportError:
            logger.warning(
                "websockets not installed. UI bridge disabled. "
                "Install with: pip install websockets"
            )
        except Exception as e:
            logger.error(f"WebSocket server failed to start: {e}")

    async def stop(self) -> None:
        """Stop the WebSocket server."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            logger.info("WebSocket server stopped")

    async def _handle_client(self, websocket, path=None) -> None:
        """Handle a connected client."""
        self._clients.add(websocket)
        client_id = id(websocket)
        logger.info(f"UI client connected (id={client_id})")

        # Send current state on connect
        await self._send(websocket, {
            "type": "initial_state",
            "data": assistant_state.to_dict(),
        })

        try:
            async for message in websocket:
                await self._handle_message(message)
        except Exception as e:
            logger.debug(f"Client disconnected: {e}")
        finally:
            self._clients.discard(websocket)
            logger.info(f"UI client disconnected (id={client_id})")

    async def _handle_message(self, raw: str) -> None:
        """Handle incoming messages from the UI."""
        try:
            msg = json.loads(raw)
            msg_type = msg.get("type", "")

            if msg_type == "confirmation_response":
                await self.bus.publish(Event(
                    type=EventType.CONFIRMATION_RECEIVED,
                    data=msg.get("data", {}),
                ))
            elif msg_type == "command_input":
                # Typed command from UI
                await self.bus.publish(Event(
                    type=EventType.STT_RESULT,
                    data={"text": msg.get("text", ""), "source": "ui"},
                ))
            elif msg_type == "mode_change":
                await self.bus.publish(Event(
                    type=EventType.MODE_CHANGED,
                    data={"mode": msg.get("mode", "default")},
                ))
            else:
                logger.debug(f"Unknown UI message type: {msg_type}")

        except json.JSONDecodeError:
            logger.warning(f"Invalid JSON from UI: {raw[:100]}")

    async def _forward_to_ui(self, event: Event) -> None:
        """Forward an event bus event to all connected UI clients."""
        if not self._clients:
            return

        payload = json.dumps({
            "type": event.type.value,
            "data": event.data,
            "timestamp": event.timestamp,
            "trace_id": event.trace_id,
        })

        dead = set()
        for client in self._clients:
            try:
                await client.send(payload)
            except Exception:
                dead.add(client)

        self._clients -= dead

    async def _send(self, websocket, data: dict) -> None:
        """Send data to a specific client."""
        try:
            await websocket.send(json.dumps(data))
        except Exception:
            pass

    async def broadcast(self, data: dict) -> None:
        """Broadcast arbitrary data to all clients."""
        if not self._clients:
            return
        payload = json.dumps(data)
        dead = set()
        for client in self._clients:
            try:
                await client.send(payload)
            except Exception:
                dead.add(client)
        self._clients -= dead
