import { h, type VNodeChild } from 'vue'

// Render a deliberately small Markdown subset as Vue nodes, never executable HTML.
export function inlineMarkdown(text: string, depth = 0): VNodeChild[] {
  if (depth > 8) return [text]
  const pattern = /(`[^`\n]+`|\*\*[^\n]+?\*\*|__[^\n]+?__|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\)|\n)/g
  const nodes: VNodeChild[] = []
  let last = 0
  for (const match of text.matchAll(pattern)) {
    nodes.push(text.slice(last, match.index))
    const token = match[0]
    if (token === '\n') nodes.push(h('br'))
    else if (token.startsWith('`')) nodes.push(h('code', token.slice(1, -1)))
    else if (token.startsWith('[')) {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token)!
      nodes.push(/^https?:\/\//i.test(link[2]!) ? h('a', { href: link[2], target: '_blank', rel: 'noopener noreferrer' }, link[1]) : link[1])
    } else {
      const strong = token.startsWith('**') || token.startsWith('__')
      nodes.push(h(strong ? 'strong' : 'em', inlineMarkdown(token.slice(strong ? 2 : 1, strong ? -2 : -1), depth + 1)))
    }
    last = match.index! + token.length
  }
  nodes.push(text.slice(last))
  return nodes
}

export function markdownBlocks(source: string): VNodeChild[] {
  const lines = source.replace(/\r\n?/g, '\n').split('\n')
  const nodes: VNodeChild[] = []
  const startsBlock = (line: string) => /^(#{1,6}\s|\s*```|\s*[-*+]\s|\s*\d+[.)]\s|>\s?)/.test(line)
  let i = 0
  while (i < lines.length) {
    const line = lines[i]!
    if (!line.trim()) { i++; continue }
    if (/^\s*```/.test(line)) {
      const code: string[] = []; i++
      while (i < lines.length && !/^\s*```/.test(lines[i]!)) code.push(lines[i++]!)
      i++; nodes.push(h('pre', [h('code', code.join('\n'))])); continue
    }
    const heading = /^(#{1,6})\s+(.+?)(?:\s+#+)?$/.exec(line)
    if (heading) { nodes.push(h(`h${heading[1]!.length}`, inlineMarkdown(heading[2]!))); i++; continue }
    if (/^>\s?/.test(line)) {
      const quote: string[] = []
      while (i < lines.length && /^>\s?/.test(lines[i]!)) quote.push(lines[i++]!.replace(/^>\s?/, ''))
      nodes.push(h('blockquote', markdownBlocks(quote.join('\n')))); continue
    }
    const list = /^(\s*)([-*+]|\d+[.)])\s+(.+)$/.exec(line)
    if (list) {
      const ordered = /^\d/.test(list[2]!)
      const items: VNodeChild[] = []
      while (i < lines.length) {
        const item = /^\s*([-*+]|\d+[.)])\s+(.+)$/.exec(lines[i]!)
        if (!item || /^\d/.test(item[1]!) !== ordered) break
        i++
        let content = item[2]!
        while (i < lines.length && /^\s+\S/.test(lines[i]!) && !startsBlock(lines[i]!)) content += '\n' + lines[i++]!.trim()
        items.push(h('li', inlineMarkdown(content)))
      }
      nodes.push(h(ordered ? 'ol' : 'ul', ordered ? { start: parseInt(list[2]!) } : {}, items)); continue
    }
    const paragraph = [line]; i++
    while (i < lines.length && lines[i]!.trim() && !startsBlock(lines[i]!)) paragraph.push(lines[i++]!)
    nodes.push(h('p', inlineMarkdown(paragraph.join('\n'))))
  }
  return nodes
}
