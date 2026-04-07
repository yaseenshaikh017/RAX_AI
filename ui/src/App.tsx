import React, { useEffect, useState, useCallback, useRef } from 'react';
import { Orb } from './components/Orb';
import { ActionTimeline } from './components/ActionTimeline';
import { CommandInput } from './components/CommandInput';
import { StatusBar } from './components/StatusBar';
import { useWebSocket } from './hooks/useWebSocket';

export type RaxPhase = 'idle' | 'listening' | 'thinking' | 'acting' | 'speaking' | 'confirming' | 'error' | 'sleeping';

export interface ActionEntry {
  id: number;
  type: string;
  action: string;
  target?: string;
  success?: boolean;
  message?: string;
  timestamp: string;
  confidence?: number;
}

function App() {
  const [phase, setPhase] = useState<RaxPhase>('idle');
  const [mode, setMode] = useState('default');
  const [history, setHistory] = useState<ActionEntry[]>([]);
  const [currentText, setCurrentText] = useState('');
  const actionId = useRef(0);

  const onMessage = useCallback((data: any) => {
    switch (data.type) {
      case 'initial_state':
        setPhase(data.data.phase as RaxPhase);
        setMode(data.data.mode);
        break;

      case 'ui_state_update':
      case 'system_ready':
        setPhase((data.data?.phase as RaxPhase) || 'idle');
        break;

      case 'stt_result':
        setCurrentText(data.data.text || '');
        setPhase('thinking');
        break;

      case 'action_executing':
        setPhase('acting');
        break;

      case 'action_completed':
      case 'action_failed': {
        const entry: ActionEntry = {
          id: ++actionId.current,
          type: data.type,
          action: data.data.action || '',
          target: data.data.target,
          success: data.data.success,
          message: data.data.message,
          timestamp: data.timestamp,
          confidence: data.data.confidence,
        };
        setHistory(prev => [entry, ...prev.slice(0, 49)]);
        setPhase('idle');
        break;
      }

      case 'tts_start':
        setPhase('speaking');
        break;
      case 'tts_done':
        setPhase('idle');
        break;

      case 'mode_changed':
        setMode(data.data.mode);
        break;

      default:
        break;
    }
  }, []);

  const { sendMessage, connected } = useWebSocket('ws://127.0.0.1:8765', onMessage);

  const handleCommand = (text: string) => {
    setCurrentText(text);
    sendMessage({ type: 'command_input', text });
  };

  return (
    <div className="rax-app" data-mode={mode}>
      <div className="rax-hud">
        <Orb phase={phase} />
        <div className="phase-label">{phase.toUpperCase()}</div>
        {currentText && <div className="current-text">{currentText}</div>}
        <CommandInput onSubmit={handleCommand} />
        <ActionTimeline entries={history} />
        <StatusBar mode={mode} connected={connected} />
      </div>
    </div>
  );
}

export default App;
