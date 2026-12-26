// Keep the original media links usable without JavaScript and in new tabs.
const films = [...document.querySelectorAll('[data-player]')];
const choices = document.querySelectorAll('.playlist [data-film]');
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
  selected.querySelector('.resume').hidden = true;
  if (autoplay) {
    playAt(video, time);
    video.focus({preventScroll: true});
  } else {
    video.pause();
    video.currentTime = time;
  }
  screen.scrollIntoView({block: 'start'});
}

function enableCopy(copy) {
  if (!navigator.clipboard?.writeText) return;
  copy.hidden = false;
  const label = copy.querySelector('span');
  const prompt = copy.parentElement.querySelector('p');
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
    timer = setTimeout(() => { label.textContent = 'Copy prompt'; }, 2500);
  });
}

enableCopy(document.querySelector('.prompt .copy'));
for (const film of films) {
  const video = film.querySelector('video');
  const chapters = [...film.querySelectorAll('[data-seek]')];
  const lesson = document.querySelector('#lesson').content.firstElementChild.cloneNode(true);
  // Show a clear play target while the browser defers the media download.
  const frame = document.createElement('div');
  frame.className = 'movie';
  const start = document.createElement('button');
  start.className = 'play-film';
  start.setAttribute('aria-label', 'Play ' + video.getAttribute('aria-label'));
  start.style.backgroundImage = 'url("' + video.poster + '")';
  start.innerHTML = '<svg aria-hidden="true"><use href="#play"/></svg>';
  video.before(frame);
  frame.append(video, start);
  video.tabIndex = -1;
  start.addEventListener('click', () => {
    start.hidden = true;
    video.tabIndex = 0;
    video.focus({preventScroll: true});
    video.play().catch(() => {});
  });
  video.addEventListener('play', () => {
    start.hidden = true;
    video.tabIndex = 0;
  }, {once: true});
  frame.after(lesson);
  const sample = lesson.querySelector('.sample');
  const resume = lesson.querySelector('.resume');
  const pause = lesson.querySelector('input');
  enableCopy(sample.querySelector('.copy'));

  let index = -1;
  function displayStep(i) {
    if (index === i) return;
    index = i;
    const current = chapters[i];
    for (const button of chapters) {
      if (button === current) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    }
    const title = current.textContent.replace(/^\d+:\d+ /, '');
    lesson.querySelector('.step-name').textContent = (i + 1) + ' / ' + chapters.length + '   ' + title;
    lesson.querySelector('.instruction').textContent = current.dataset.tip;
    sample.hidden = !current.dataset.prompt;
    sample.querySelector('p').textContent = current.dataset.prompt || '';
    sample.querySelector('.copy span').textContent = 'Copy prompt';
    resume.hidden = true;
  }
  const stepAt = () => Math.max(0, chapters.findLastIndex(button => Number(button.dataset.seek) <= video.currentTime + .01));
  function jump(i) {
    resume.hidden = true;
    const time = chapters[i].dataset.seek;
    displayStep(i);
    playAt(video, Number(time));
    history.replaceState(null, '', '#' + film.dataset.player + '-' + time);
  }
  chapters.forEach((button, i) => button.addEventListener('click', () => jump(i)));
  resume.addEventListener('click', () => {
    jump(index + 1);
    video.focus({preventScroll: true});
  });
  video.addEventListener('seeking', () => {
    resume.hidden = true;
    displayStep(stepAt());
  });
  video.addEventListener('play', () => {
    if (!resume.hidden) jump(index + 1);
  });
  video.addEventListener('timeupdate', () => {
    if (film.hidden || video.seeking || !resume.hidden) return;
    const next = chapters[index + 1];
    if (pause.checked && !video.paused && next && video.currentTime >= Number(next.dataset.seek) - .16) {
      video.pause();
      resume.hidden = false;
      return;
    }
    displayStep(stepAt());
  });
  displayStep(0);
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
  const match = location.hash.match(/^#([a-z]+)(?:-(\d+(?:\.\d+)?))?$/);
  if (match && films.some(film => film.dataset.player === match[1])) {
    showFilm(match[1], Number(match[2] || 0), false);
  } else {
    for (const film of films) film.querySelector('video').pause();
  }
}
window.addEventListener('hashchange', restoreFilm);
restoreFilm();
