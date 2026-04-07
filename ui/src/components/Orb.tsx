import React from 'react';
import type { RaxPhase } from '../App';

interface OrbProps {
  phase: RaxPhase;
}

export const Orb: React.FC<OrbProps> = ({ phase }) => {
  return (
    <div className={`orb-container orb-${phase}`}>
      {/* Outer glow ring */}
      <div className="orb-glow" />

      {/* Main orb body */}
      <div className="orb-core">
        <div className="orb-inner" />
      </div>

      {/* Ripple effects for acting state */}
      {phase === 'acting' && (
        <>
          <div className="orb-ripple ripple-1" />
          <div className="orb-ripple ripple-2" />
        </>
      )}

      {/* Pulse rings for listening */}
      {phase === 'listening' && (
        <div className="orb-pulse-ring" />
      )}

      {/* Scanning effect for thinking */}
      {phase === 'thinking' && (
        <div className="orb-scan" />
      )}
    </div>
  );
};
