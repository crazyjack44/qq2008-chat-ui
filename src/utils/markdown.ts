import { escapeHtml } from './html';

function renderInlineMarkdown(escaped: string): string {
  let out = escaped;
  const codeTokens: string[] = [];
  out = out.replace(/`([^`\n]+)`/g, (_m, c: string) => {
    const idx = codeTokens.length;
    codeTokens.push(`<code>${c}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label: string, url: string) => {
    return `<a href="${url}" data-ext-link="${url}">${label}</a>`;
  });
  out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
  out = out.replace(/\u0000CODE(\d+)\u0000/g, (_m, idx: string) => codeTokens[Number(idx)] || '');
  return out;
}

export function renderMarkdown(raw: string): string {
  const source = String(raw ?? '').replace(/\r\n/g, '\n');
  const blocks: string[] = [];
  const fenceRegex = /```([A-Za-z0-9_+#-]*)\n([\s\S]*?)```/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  const heading = /^(#{1,4})\s+(\S.*)$/;
  const renderTextChunk = (chunk: string) => {
    const lines = chunk.split('\n');
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        i += 1;
        continue;
      }
      const hMatch = line.match(heading);
      if (hMatch) {
        const lvl = hMatch[1].length;
        blocks.push(`<h${lvl}>${renderInlineMarkdown(escapeHtml(hMatch[2]))}</h${lvl}>`);
        i += 1;
        continue;
      }
      if (line.startsWith('>')) {
        const qLines: string[] = [];
        while (i < lines.length && lines[i].startsWith('>')) {
          qLines.push(lines[i].replace(/^>\s?/, ''));
          i += 1;
        }
        blocks.push(`<blockquote>${qLines.map((l) => renderInlineMarkdown(escapeHtml(l))).join('<br/>')}</blockquote>`);
        continue;
      }
      if (/^\s*[-*•]\s+/.test(line)) {
        const items: string[] = [];
        while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
          items.push(`<li>${renderInlineMarkdown(escapeHtml(lines[i].replace(/^\s*[-*•]\s+/, '')))}</li>`);
          i += 1;
        }
        blocks.push(`<ul>${items.join('')}</ul>`);
        continue;
      }
      if (/^\s*\d+[.)]\s+/.test(line)) {
        const items: string[] = [];
        while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
          items.push(`<li>${renderInlineMarkdown(escapeHtml(lines[i].replace(/^\s*\d+[.)]\s+/, '')))}</li>`);
          i += 1;
        }
        blocks.push(`<ol>${items.join('')}</ol>`);
        continue;
      }
      // Always consume the first line, even for a partial streamed block.
      const pLines = [renderInlineMarkdown(escapeHtml(lines[i++]))];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !heading.test(lines[i]) &&
        !lines[i].startsWith('>') &&
        !/^\s*[-*•]\s+/.test(lines[i]) &&
        !/^\s*\d+[.)]\s+/.test(lines[i])
      ) {
        pLines.push(renderInlineMarkdown(escapeHtml(lines[i])));
        i += 1;
      }
      blocks.push(`<p>${pLines.join('<br/>')}</p>`);
    }
  };

  while ((match = fenceRegex.exec(source)) !== null) {
    renderTextChunk(source.slice(lastIndex, match.index));
    const lang = (match[1] || 'code').trim();
    const code = match[2];
    const encoded = escapeHtml(code);
    blocks.push(
      `<div class="qq-code-wrap"><div class="qq-code-head"><span>${escapeHtml(lang)}</span><button type="button" class="qq-code-copy" data-copy-code="${escapeHtml(code)}">复制</button></div><pre><code>${encoded}</code></pre></div>`
    );
    lastIndex = fenceRegex.lastIndex;
  }
  renderTextChunk(source.slice(lastIndex));
  return blocks.join('');
}
