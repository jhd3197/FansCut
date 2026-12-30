import { createRoot } from 'react-dom/client';
import { useRef, useState } from 'react';
import { CollectionPoster } from '../src/components/CollectionPoster.jsx';
import { covers, defaultCover } from '../src/lib/collectionPoster.js';
import logo from '../src/brand/logo-white.svg';
import '../src/styles.css';
import './poster-studio.css';

const examples = JSON.parse(document.getElementById('collections').textContent);

function Studio() {
  const [index, setIndex] = useState(0);
  const [custom, setCustom] = useState(null);
  const input = useRef(null);
  function open(e) {
    const films = Array.from(e.target.files, file => ({
      file, title: file.name.replace(/\.[^.]+$/, ''), year: file.name.match(/\b(?:19|20)\d\d\b/)?.[0],
    }));
    if (films.length) {
      setIndex(-1);
      setCustom({ name: 'My collection', films, id: Date.now() });
    }
    e.target.value = '';
  }
  return <main className="poster-studio">
    <header>
      <img src={logo} width="123" alt="FansCut" />
      <h1>Collection posters</h1>
      <input hidden multiple type="file" ref={input} accept="image/jpeg,image/png,image/webp" onChange={open} />
      <button type="button" className="btn" onClick={() => input.current.click()}>New from images</button>
    </header>
    <div className="studio-body">
      <nav aria-label="Examples">
        {examples.map((item,i) => <button key={i} type="button" aria-pressed={index === i} onClick={() => setIndex(i)}>
          {item.thumb && <img src={item.thumb} alt="" />}
          <span>{item.name}<small>{covers[item.style || defaultCover(item.films.length)].label}</small></span>
        </button>)}
      </nav>
      <CollectionPoster key={index < 0 ? custom.id : index} collection={index < 0 ? custom : examples[index]} />
    </div>
  </main>;
}

createRoot(document.getElementById('root')).render(<Studio />);
