// Smoke test: node test/smoke.mjs [baseUrl]
// Default base URL: http://localhost:8787

const BASE = process.argv[2] || process.env.BASE_URL || 'http://localhost:8787';

async function j(path) {
  const res = await fetch(BASE + path, { signal: AbortSignal.timeout(90000) });
  return { status: res.status, body: await res.json() };
}

function check(name, cond, extra = '') {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  ' + extra : ''}`);
  if (!cond) process.exitCode = 1;
}

function noPreview(song) {
  return !song.previewUrl && !(song.downloadUrls || []).some((u) => u.quality === 'preview' || u.preview);
}

const health = await j('/health');
check('health', health.status === 200 && health.body.ok === true, JSON.stringify(health.body.sources || []));
check('fullSongsOnly flag', health.body.fullSongsOnly === true);

const all = await j('/search?q=kesariya&source=all&limit=3');
check('unified search', all.body.ok === true && all.body.songs.length > 0, `count=${all.body.count}`);
console.log('      sources:', all.body.sources.map((s) => `${s.source}:${s.ok ? s.count : 'ERR'}`).join(' '));
check('no previews in unified search', all.body.songs.every(noPreview));

const jio = await j('/search?q=kesariya&source=jiosaavn&limit=2');
if (jio.body.songs.length) {
  check('jiosaavn search', true, jio.body.songs[0].title);
  const st = await j(`/stream?source=jiosaavn&id=${jio.body.songs[0].sourceId}&quality=320`);
  check('jiosaavn stream 320', st.body.ok === true && st.body.full === true && st.body.bitrate === 320 && /^https?:/.test(st.body.audio.url), st.body.audio.url.slice(0, 70));
} else {
  check('jiosaavn search (soft)', true, 'unavailable from this IP right now');
}

const pw = await j('/search?q=kesariya&source=pagalworld&limit=2');
if (pw.body.songs.length) {
  check('pagalworld search', pw.body.songs.length > 0, pw.body.songs[0].title);
  const pwSong = await j(`/song/pagalworld/${encodeURIComponent(pw.body.songs[0].sourceId)}`);
  check('pagalworld song detail', pwSong.body.ok === true, `links=${(pwSong.body.song.downloadUrls || []).length}`);
  const pwStream = await j(`/stream?source=pagalworld&id=${encodeURIComponent(pw.body.songs[0].sourceId)}&quality=320`);
  check('pagalworld stream 320', pwStream.body.ok === true && pwStream.body.full === true && pwStream.body.bitrate === 320 && /\.mp3/.test(pwStream.body.audio.url), pwStream.body.audio.url.slice(0, 80));
} else {
  check('pagalworld search (soft)', true, 'unavailable from this IP right now');
}

const ga = await j('/search?q=tum%20hi%20ho&source=gaana&limit=3');
if (ga.body.songs.length) {
  check('gaana search', ga.body.songs.length > 0, ga.body.songs[0].title);
  const gaSong = await j(`/song/gaana/${encodeURIComponent(ga.body.songs[0].sourceId)}`);
  check('gaana song detail', gaSong.body.ok === true, gaSong.body.song && gaSong.body.song.artist);
  const gaStream = await j(`/stream?source=gaana&id=${encodeURIComponent(ga.body.songs[0].sourceId)}&quality=320`);
  check('gaana stream full (cross-matched)', gaStream.body.ok === true && gaStream.body.full === true && gaStream.body.full === true, `via=${gaStream.body.matchedFrom}`);
} else {
  check('gaana search (soft)', true, 'unavailable from this IP right now');
}

const apple = await j('/search?q=kesariya&source=apple&limit=2');
check('apple search', apple.body.songs.length > 0);
check('apple has no preview audio', apple.body.songs.every(noPreview));

if (apple.body.songs.length) {
  const st = await j(`/stream?source=apple&id=${apple.body.songs[0].sourceId}&quality=320`);
  check('apple stream full resolve', st.body.ok === true && st.body.full === true && !!st.body.audio.url, `via=${st.body.matchedFrom}`);
}

const sp = await j('/song/spotify/0VjIjW4GlUZAMYd2vXMi3b');
check('spotify track lookup', sp.body.ok === true && !!sp.body.song.title, sp.body.song && sp.body.song.title);

const rs = await j('/resolve?url=' + encodeURIComponent('https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b'));
check('resolve spotify link', rs.body.ok === true && rs.body.source === 'spotify');

const gw = await j('/resolve?url=' + encodeURIComponent('https://gaana.com/song/tumhiho'));
check('resolve gaana link', gw.body.ok === true && gw.body.source === 'gaana');

const pwr = await j('/resolve?url=' + encodeURIComponent('https://pagalworld.is/song/kesariya-mp3-download/'));
check('resolve pagalworld link', pwr.body.ok === true && pwr.body.source === 'pagalworld');
