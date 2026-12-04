// An Agent's answer as markdown, the way 「질의·액션」 shows answers (.markdown-body) — but its raw HTML shows as
// text and links are only http(s) · #: the answer can be steered by what an app put in its request, and this
// screen is the one that may approve and run actions. Same rules as Ontologic Platform (web/src/ask/markdown.js).
import { Marked } from 'marked'

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

const md = new Marked({ gfm: true, breaks: true })
md.use({
  renderer: {
    html(token) { return esc(token.text ?? token.raw ?? '') },
    link({ href, title, tokens }) {
      const text = this.parser.parseInline(tokens)
      if (!/^(https?:|#)/i.test(String(href || ''))) return text
      return `<a href="${esc(href)}"${title ? ` title="${esc(title)}"` : ''} target="_blank" rel="noopener noreferrer">${text}</a>`
    },
    image({ text }) { return esc(text || '') },
  },
})

export const renderMarkdown = (text) => md.parse(String(text || ''))
