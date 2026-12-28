// @ts-check
// Small words for counts, as people say them.
const NUMBERS = ['none', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export const inWords = (n) => NUMBERS[n] ?? n.toLocaleString('en');

// "One film", "Three films": how a sentence starts.
export const filmsInWords = (n) => cap(`${inWords(n)} film${n === 1 ? '' : 's'}`);

// "You have all three." for a cut whose films are all here.
export const haveAll = (n) => (n === 1 ? 'You have it.' : n === 2 ? 'You have both.' : `You have all ${inWords(n)}.`);

// "A", "A and B", "A, B and C"
export const listed = (names) => (names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);

// A short description as a sentence, whether its writer closed it or not.
export const sentence = (text) => (text ? (/[.!?…]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`) : '');
