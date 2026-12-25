// Keep the original media links usable without JavaScript and in new tabs.
const films = [...document.querySelectorAll('[data-player]')];
const choices = document.querySelectorAll('.playlist a');
const screen = document.querySelector('.screen');

function playAt(video, time) {
  video.currentTime = time;
  // Browsers that restrict playback still offer the native Play control.
  video.play().catch(() => {});
}

function showFilm(name, time, autoplay) {
  const selected = films.find(film => film.dataset.player === name);
  if (!selected) return;
  for (const film of films) {
    film.hidden = film !== selected;
    if (film.hidden) film.querySelector('video').pause();
  }
  for (const link of choices) {
    if (link.dataset.film === name) link.setAttribute('aria-current', 'true');
    else link.removeAttribute('aria-current');
  }
  const video = selected.querySelector('video');
  if (autoplay) {
    playAt(video, time);
    video.focus({preventScroll: true});
  } else {
    video.pause();
    video.currentTime = time;
  }
  screen.scrollIntoView({block: 'start'});
}

for (const film of films) {
  const video = film.querySelector('video');
  const chapters = [...film.querySelectorAll('[data-seek]')];
  for (const chapter of chapters) {
    chapter.addEventListener('click', () => {
      playAt(video, Number(chapter.dataset.seek));
      history.replaceState(null, '', '#' + film.dataset.player + '-' + chapter.dataset.seek);
    });
  }
  video.addEventListener('timeupdate', () => {
    const current = chapters.filter(button => Number(button.dataset.seek) <= video.currentTime).pop();
    for (const button of chapters) {
      if (button === current) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    }
  });
}

for (const link of document.querySelectorAll('[data-film]')) {
  link.addEventListener('click', event => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const {film, time} = link.dataset;
    const hash = '#' + film + (time ? '-' + time : '');
    if (location.hash !== hash) history.pushState(null, '', hash);
    showFilm(film, Number(time || 0), true);
  });
}

// Shared links open the selected example without starting sound.
function restoreFilm() {
  const match = location.hash.match(/^#(lift|chassis|fixture|motion)(?:-(\d+(?:\.\d+)?))?$/);
  if (match) {
    showFilm(match[1], Number(match[2] || 0), false);
  } else {
    for (const film of films) film.querySelector('video').pause();
  }
}
window.addEventListener('hashchange', restoreFilm);
restoreFilm();

const copy = document.querySelector('.copy');
if (navigator.clipboard?.writeText) {
  copy.hidden = false;
  const label = copy.querySelector('span');
  const prompt = document.querySelector('.prompt p');
  let timer;
  copy.addEventListener('click', async () => {
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(prompt.textContent);
      label.textContent = 'Copied';
    } catch {
      window.getSelection().selectAllChildren(prompt);
      label.textContent = 'Text selected · press ⌘C';
    }
    timer = setTimeout(() => { label.textContent = 'Copy prompt'; }, 3000);
  });
}
