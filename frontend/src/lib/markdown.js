// Tiny, safe markdown renderer (escape first, then format). No raw HTML passes through.
// Supported: ATX headings, hr, pipe tables, ordered/unordered lists, fenced + inline code,
// **bold**, *italic*, [links](url), bare urls, and single newlines inside a paragraph (<br>).
import { t } from './i18n.js'
const NS = '\u0000'
export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}
const URL_RE = /(https?:\/\/[^\s<)]+)/g
function inline(s) {
  let x = s
  x = x.replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
  x = x.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  x = x.replace(/(^|[\s(])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  x = x.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
  x = x.replace(/(^|[\s>])(https?:\/\/[^\s<)]+)/g, (m, pre, url) => `${pre}<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`)
  return x
}
export function md(src) {
  const text = String(src ?? '').replace(/\r\n?/g, '\n')
  const fences = []
  let s = esc(text).replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
    // header: language label + copy button (the chat handles the click by delegation: `data-copy-code`)
    const head = `<div class="codeblk__head"><span class="codeblk__lang">${lang || 'text'}</span>`
      + `<button type="button" class="codeblk__copy" data-copy-code aria-label="${esc(t('Copy code'))}">${esc(t('Copy'))}</button></div>`
    fences.push(`<div class="codeblk" data-lang="${lang}">${head}<pre class="code"><code>${code.replace(/\n$/, '')}</code></pre></div>`)
    return `${NS}${fences.length - 1}${NS}`
  })
  const lines = s.split('\n')
  const out = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) { i++; continue }
    const fence = line.match(new RegExp(`^${NS}(\\d+)${NS}$`))
    if (fence) { out.push(fences[+fence[1]]); i++; continue }
    if (/^\s*([-*_])\s*\1\s*\1[\s\S]*$/.test(line) && /^\s*([-*_]\s*){3,}$/.test(line)) { out.push('<hr>'); i++; continue }
    // pipe table: header + separator
    if (/^\s*\|/.test(line) && /^\s*\|[\s:|-]+\|?\s*$/.test(lines[i + 1] || '')) {
      const cells = r => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim())
      const head = cells(line)
      i += 2
      const rows = []
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(cells(lines[i])); i++ }
      out.push(`<div class="tblwrap"><table><thead><tr>${head.map(h => `<th>${inline(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`)
      continue
    }
    let m = line.match(/^(#{1,6})\s+(.*)$/)
    if (m) { const n = Math.min(m[1].length, 3); out.push(`<h${n} class="h${n}">${inline(m[2])}</h${n}>`); i++; continue }
    if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) {
      const lis = []
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { lis.push(`<li>${inline(lines[i].replace(/^\s*[-*+]\s+/, ''))}</li>`); i++ }
      out.push(`<ul>${lis.join('')}</ul>`)
      continue
    }
    if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
      const lis = []
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { lis.push(`<li>${inline(lines[i].replace(/^\s*\d+[.)]\s+/, ''))}</li>`); i++ }
      out.push(`<ol>${lis.join('')}</ol>`)
      continue
    }
    const para = [line]
    i++
    while (i < lines.length && lines[i].trim() && !/^\s*(#{1,6}\s|[-*+]\s|\d+[.)]\s|\|)/.test(lines[i])
      && !new RegExp(`^${NS}\\d+${NS}$`).test(lines[i])) { para.push(lines[i]); i++ }
    out.push(`<p>${para.map(inline).join('<br>')}</p>`)
  }
  return out.join('')
}

// Markdown source for the computer panel's editor: GitHub-light-ish colours, no line numbers.
export function mdSource(src, wrapPaths = false) {
  const lines = String(src ?? '').replace(/\r\n?/g, '\n').split('\n')
  const markup = lines.map(line => {
    let h = esc(line)
    if (/^\s*(#{1,6})\s/.test(line)) return `<span class="k-h">${h}</span>`
    if (/^\s*([-*_]\s*){3,}$/.test(line)) return `<span class="k-h">${h}</span>`
    h = h.replace(/\*\*([^*]+)\*\*/g, '<span class="k-b">**$1**</span>')
    h = h.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<span class="k-p">[</span>$1<span class="k-p">](</span><span class="k-u">$2</span><span class="k-p">)</span>')
    h = h.replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<span class="k-u">$2</span>')
    h = h.split(/(<span class="k-[bu]">.*?<\/span>|<[^>]+>)/).map((t, i) => (i % 2 ? t : t.replace(/[()[\]{}]/g, '<span class="k-p">$&</span>'))).join('')
    return h || '&nbsp;'
  }).join('\n')
  return wrapPaths ? markup.split(/(<[^>]+>)/).map((part, i) =>
    i % 2 ? part : part.replace(/\/(?!\/)(?=\S)/g, '/<wbr>')).join('') : markup
}
