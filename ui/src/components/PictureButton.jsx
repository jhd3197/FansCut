import { useRef } from 'react';

// Pick a picture from this computer: an AI poster, a photo, anything.
export function PictureButton({ label = 'Upload a picture', disabled, onPick }) {
  const input = useRef(null);
  return (
    <>
      <input ref={input} type="file" hidden accept="image/png,image/jpeg,image/webp" aria-label={label}
        onChange={(e) => { const file = e.target.files[0]; e.target.value = ''; if (file) onPick(file); }} />
      <button type="button" className="btn btn-sm" disabled={disabled} onClick={() => input.current.click()}>{label}</button>
    </>
  );
}
