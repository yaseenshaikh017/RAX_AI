import React from 'react';

interface StatusBarProps {
  mode: string;
  connected: boolean;
}

export const StatusBar: React.FC<StatusBarProps> = ({ mode, connected }) => {
  return (
    <div className="status-bar">
      <div className="status-item">
        <span className={`dot ${connected ? 'connected' : 'disconnected'}`} />
        {connected ? 'Connected' : 'Disconnected'}
      </div>
      <div className="status-item mode-indicator">
        {mode.toUpperCase()} MODE
      </div>
    </div>
  );
};
