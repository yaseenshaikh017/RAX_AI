import React, { useState, useRef } from 'react';

interface CommandInputProps {
  onSubmit: (text: string) => void;
}

export const CommandInput: React.FC<CommandInputProps> = ({ onSubmit }) => {
  const [value, setValue] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const text = value.trim();
    if (text) {
      onSubmit(text);
      setValue('');
    }
  };

  return (
    <form className="command-input" onSubmit={handleSubmit}>
      <span className="input-prefix">›</span>
      <input
        ref={inputRef}
        type="text"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Type a command..."
        autoFocus
      />
    </form>
  );
};
