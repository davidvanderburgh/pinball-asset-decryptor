// css/arcade.css, fetched the first time the screensaver or the game opens (PAD-2541)
let got = null;
export function styles() {
  return got || (got = new Promise((done) => {
    const l = document.createElement("link");
    l.rel = "stylesheet"; l.href = "/static/css/arcade.css"; l.onload = l.onerror = () => done();
    document.head.appendChild(l);
  }));
}
