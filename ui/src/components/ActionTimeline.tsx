import React from 'react';
import type { ActionEntry } from '../App';

interface TimelineProps {
  entries: ActionEntry[];
}

export const ActionTimeline: React.FC<TimelineProps> = ({ entries }) => {
  if (!entries.length) {
    return <div className="timeline-empty">Awaiting commands...</div>;
  }

  return (
    <div className="action-timeline">
      {entries.map((entry) => (
        <div
          key={entry.id}
          className={`action-card ${entry.success === false ? 'failed' : 'success'}`}
        >
          <div className="action-card-header">
            <span className="action-badge">
              {entry.success === false ? '✗' : '✓'}
            </span>
            <span className="action-name">{entry.action}</span>
            {entry.confidence !== undefined && (
              <span className={`confidence-badge ${
                entry.confidence >= 0.85 ? 'high' :
                entry.confidence >= 0.70 ? 'medium' : 'low'
              }`}>
                {Math.round(entry.confidence * 100)}%
              </span>
            )}
          </div>
          {entry.target && (
            <div className="action-target">{entry.target}</div>
          )}
          {entry.message && (
            <div className="action-message">{entry.message}</div>
          )}
          <div className="action-time">
            {new Date(entry.timestamp).toLocaleTimeString()}
          </div>
        </div>
      ))}
    </div>
  );
};
