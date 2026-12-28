class DummyElement extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({ mode: 'open' });
    root.innerHTML = '<style>p { color: rgb(4, 5, 6); }</style><p>Plain web component</p>';
  }
}
customElements.define('dummy-element', DummyElement);
