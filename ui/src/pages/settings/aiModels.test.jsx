// @vitest-environment jsdom
import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { AiModels, matching } from './AiModels.jsx';

const model = (id, vision = true) => ({ id, name: id.split('/')[1], vision, input_price: null });
const PROVIDERS = [
  { id: 'codex', name: 'Codex', models: [model('codex/default', false)] },
  { id: 'ollama', name: 'Ollama', models: [model('ollama/small-llama'), model('ollama/big-one')] },
];
let sent;
const answer = (body) => ({ ok: true, status: 200, headers: new Headers({ 'content-type': 'application/json' }), json: async () => body, text: async () => JSON.stringify(body) });

beforeEach(() => {
  sent = [];
  vi.stubGlobal('fetch', vi.fn(async (url, opts) => {
    sent.push([String(url), JSON.parse(opts.body)]);
    if (String(url).includes('/ai/try')) return answer({ ok: true, message: 'ollama/big-one answered in 2 s' });
    return answer({ providers: PROVIDERS, keys: [{ provider: 'openai' }, { provider: 'groq' }] });
  }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function Page({ start = {} }) {
  const [ai, setAi] = useState({ model: '', vision_model: '', keys: {}, base_url: '', ...start });
  return <AiModels ai={ai} put={(k, v) => setAi((x) => ({ ...x, [k.slice(3)]: v }))} />;
}
const pickIn = (name) => fireEvent.click(screen.getByRole('button', { name }));

it('finds a model by its name or by who makes it', () => {
  const ids = (typed, pictures) => matching(PROVIDERS, typed, pictures).flatMap((p) => p.models.map((m) => m.id));
  expect(ids('llama')).toEqual(['ollama/small-llama']);
  expect(ids('ollama big')).toEqual(['ollama/big-one']);
  expect(ids('', true)).not.toContain('codex/default');
  expect(ids('nothing')).toEqual([]);
});

it('picks a model from the list and tries it', async () => {
  render(<Page />);
  await waitFor(() => expect(sent.length).toBe(1));
  pickIn('Model: none yet');
  const search = await screen.findByRole('combobox', { name: 'Search for a model' });
  await screen.findByRole('option', { name: /big-one/ });
  fireEvent.change(search, { target: { value: 'big' } });
  fireEvent.keyDown(search, { key: 'Enter' });
  expect(screen.getByRole('button', { name: 'Model: ollama/big-one' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
  expect(await screen.findByText('ollama/big-one answered in 2 s')).toBeTruthy();
  expect(sent.at(-1)[1].ai.model).toBe('ollama/big-one');
});

it('takes a name that is not in the list', async () => {
  render(<Page />);
  pickIn('Model: none yet');
  fireEvent.change(await screen.findByRole('combobox', { name: 'Search for a model' }), { target: { value: 'my-own' } });
  fireEvent.click(screen.getByRole('option', { name: 'Use “my-own”' }));
  expect(screen.getByRole('button', { name: 'Model: my-own' })).toBeTruthy();
});

it('says when the model can’t look at pictures', async () => {
  render(<Page start={{ model: 'codex/default' }} />);
  expect(await screen.findByText(/can’t look at pictures/)).toBeTruthy();
});

it('adds a key for one provider, and looks for its models before it is saved', async () => {
  render(<Page />);
  const add = screen.getByRole('combobox', { name: 'Add a key' });
  await within(add).findByRole('option', { name: 'OpenAI' });
  fireEvent.change(add, { target: { value: 'openai' } });
  fireEvent.click(screen.getByRole('button', { name: 'Set' }));
  fireEvent.change(screen.getByLabelText('OpenAI key'), { target: { value: 'sk-typed' } });
  await waitFor(() => expect(sent.at(-1)[1].ai.keys).toEqual({ openai: 'sk-typed' }), { timeout: 2000 });
  expect(within(add).queryByRole('option', { name: 'OpenAI' })).toBeNull();
});
