"""SAFENEST legal HTML parser experiment v0.3 (prototype; NOT legal verification).

Usage:
 python safenest_legal_parser_v02.py --zip raw_html_files.zip --output legal_parser_v03_output --diagnostics 'Pasted text(1).txt'
Requires beautifulsoup4, lxml. No provider API, database, or GPU required.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, Tag

PARSER_VERSION = "colab_pilot_v0.3"
ARTICLE_RE = re.compile(r"^Điều\s+(\d+[a-zđ]?)\s*[.:\-–]?\s*(.*)$", re.I)
CHAPTER_RE = re.compile(r"^Chương\s+([IVXLCDM]+|\d+)\b", re.I)
SECTION_RE = re.compile(r"^Mục\s+(\d+|[IVXLCDM]+)\b", re.I)
PART_RE = re.compile(r"^Phần\s+([IVXLCDM]+|\d+)\b", re.I)
CLAUSE_RE = re.compile(r"^(\d{1,3})[.)]\s+(.+)$", re.S)
POINT_RE = re.compile(r"^([a-zđ])\)\s+(.+)$", re.I | re.S)
AMEND_RE = re.compile(r"\b(sửa đổi|bổ sung|thay thế|bãi bỏ)\b", re.I)
AMEND_TARGET_RE = re.compile(r"\b(Điều|Khoản|Điểm)\s+([\w,\s]+?)(?=\s+(?:được|của|tại|như|và|theo|này|sau)|[:,.]|$)", re.I)
START_QUOTES = '“"'
END_QUOTES = '”"'
SKIP_TAGS = {'script', 'style', 'noscript', 'svg'}
CONTENT_TAGS = {'p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre'}


def clean_text(s: str) -> str:
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", s).strip())


def semantic_blocks(html: str) -> list[dict[str, Any]]:
    """Emit each visible HTML text unit ONCE; capture table shape independently.

    Source positions are DOM block indices, not character offsets into original HTML.
    This routine is deliberately conservative; complex/merged tables require review.
    """
    soup = BeautifulSoup(html, 'lxml')
    for el in soup.find_all(SKIP_TAGS):
        el.decompose()
    root = soup.body or soup
    blocks: list[dict[str, Any]] = []

    def emit(kind: str, text: str, tag: Tag, **extra: Any) -> None:
        t = clean_text(text)
        if not t:
            return
        blocks.append({
            'block_index': len(blocks), 'kind': kind, 'text': t,
            'html_tag': tag.name, 'html_classes': tag.get('class', []),
            'dom_path': dom_path(tag), **extra,
        })

    def visit(node: Tag) -> None:
        if not isinstance(node, Tag):
            return
        if node.name == 'table':
            rows = []
            for tr in node.find_all('tr'):
                if tr.find_parent('table') is not node:
                    continue
                cells = []
                for c in tr.find_all(['th', 'td'], recursive=False):
                    cells.append({
                        'text': clean_text(c.get_text(' ', strip=True)),
                        'tag': c.name,
                        'rowspan': int(c.get('rowspan', '1')) if str(c.get('rowspan','1')).isdigit() else 1,
                        'colspan': int(c.get('colspan', '1')) if str(c.get('colspan','1')).isdigit() else 1,
                    })
                rows.append(cells)
            # No flattening as source-of-truth: preserve rows and cells.
            representation = '\n'.join(' | '.join(c['text'] for c in row) for row in rows)
            emit('table', representation, node, rows=rows)
            return
        children = [x for x in node.children if isinstance(x, Tag)]
        # For containers containing nested paragraph/blocks, walk children rather
        # than emit the whole parent's text (which would duplicate descendants).
        has_block_descendant = any(x.name in CONTENT_TAGS or x.name == 'table' for x in node.find_all(True))
        if node.name in CONTENT_TAGS and not has_block_descendant:
            emit('text', node.get_text(' ', strip=True), node)
            return
        # Keep direct text nodes interleaved with children, not silently discarded.
        direct_acc: list[str] = []
        def flush() -> None:
            if direct_acc:
                emit('text', ' '.join(direct_acc), node)
                direct_acc.clear()
        for child in node.children:
            if isinstance(child, Tag):
                if child.name in {'span', 'b', 'strong', 'i', 'em', 'u', 'a', 'font', 'sup', 'sub', 'br'}:
                    direct_acc.append(child.get_text(' ', strip=True) if child.name != 'br' else ' ')
                else:
                    flush()
                    visit(child)
            else:
                v = str(child).strip()
                if v:
                    direct_acc.append(v)
        flush()

    visit(root)
    for i, b in enumerate(blocks):
        b['block_index'] = i
    return blocks


def dom_path(tag: Tag) -> str:
    parts = []
    current: Tag | None = tag
    while isinstance(current, Tag) and current.name != '[document]':
        parent = current.parent
        siblings = [x for x in parent.children if isinstance(x, Tag) and x.name == current.name] if parent else []
        index = siblings.index(current) + 1 if current in siblings else 1
        parts.append(f'{current.name}[{index}]')
        current = parent if isinstance(parent, Tag) else None
    return '/'.join(reversed(parts))


def text_classify(text: str) -> tuple[str, str | None]:
    """Pure lexical hints; NOT authoritative semantic labels."""
    stripped = text.lstrip('“”"\' \t')
    for kind, rgx in [('part', PART_RE), ('chapter', CHAPTER_RE), ('section', SECTION_RE), ('article', ARTICLE_RE)]:
        match = rgx.match(stripped)
        if match:
            return kind, match.group(1)
    match = POINT_RE.match(stripped)
    if match:
        return 'point_candidate', match.group(1).lower()
    match = CLAUSE_RE.match(stripped)
    if match:
        return 'clause_candidate', match.group(1)
    return 'unclassified', None


def detect_attached_start(blocks: list[dict[str, Any]]) -> set[int]:
    """High precision: QUY ĐỊNH/QUY CHẾ/ĐIỀU LỆ AFTER document articles,
    with '(Ban hành kèm theo ...)' within next 7 blocks.
    """
    starts = set()
    prior_articles = 0
    for i,b in enumerate(blocks):
        t=b['text'].upper()
        if b['kind']=='table':
            continue
        if re.match(r'^ĐIỀU\s+\d+', t):
            prior_articles += 1
        if prior_articles == 0 or not re.fullmatch(r'(QUY ĐỊNH|QUY CHẾ|ĐIỀU LỆ)', t):
            continue
        nearby = ' '.join(x['text'] for x in blocks[i+1:i+8])
        if re.search(r'ban hành kèm theo', nearby, re.I):
            starts.add(i)
    return starts


def is_amendment_instruction(text: str) -> bool:
    """Identify operative amendment listing items, not quoted operative legal text.

    This is conservative: a numbered primary item introducing replacement text
    is distinct from the numbered text of the replacement itself.
    """
    t = text.strip().lstrip('“”"\' ')
    if not re.match(r'^\d{1,3}[.)]\s+', t):
        return False
    return bool(AMEND_RE.search(t) and re.search(r'\b(Điều|Khoản|Điểm)\b',t,re.I)
                and re.search(r'(?:như\s+sau\s*:|được\s+(?:sửa đổi|bổ sung|thay thế)|bãi bỏ)',t,re.I))


def mark_quotes(blocks: list[dict[str, Any]]) -> None:
    """Conservative state machine for amendment quotations across blocks.

    A *new* primary amendment item always takes priority over an unclosed
    quotation. When this boundary is inferred, report ambiguity for review.
    Neither an inferred boundary nor quote matching proves legal validity.
    """
    active = False
    instruction_index: int | None = None
    quote_style: str | None = None
    last_quoted: int | None = None
    for i, b in enumerate(blocks):
        txt = b['text'].strip()
        b['quoted_amendment'] = False
        b['amendment_instruction'] = False
        if b['kind'] == 'table':
            if active:
                b['warnings'].append('TABLE_INSIDE_AMENDMENT_QUOTE')
                b['quoted_amendment'] = True
                b['amendment_instruction_block'] = instruction_index
                last_quoted = i
            continue

        instruction = is_amendment_instruction(txt)
        if instruction:
            if active:
                # Boundary inferred, not a semantic assertion; never attach the
                # new instruction as a child of the previous quoted provision.
                b['warnings'].append('INFERRED_QUOTE_BOUNDARY_BEFORE_NEW_AMENDMENT')
            active = False
            quote_style = None
            instruction_index = i
            b['amendment_instruction'] = True
            continue

        starts_curly = txt.startswith('“')
        starts_straight = txt.startswith('"')
        if not active and instruction_index is not None and i-instruction_index <= 3 and (starts_curly or starts_straight):
            active = True
            quote_style = 'curly' if starts_curly else 'straight'
        if active:
            b['quoted_amendment'] = True
            b['amendment_instruction_block'] = instruction_index
            last_quoted = i
            closes = txt.endswith('”') if quote_style == 'curly' else txt.endswith('"')
            if closes:
                active = False
                instruction_index = None
                quote_style = None
        elif instruction_index is not None and i-instruction_index > 3:
            instruction_index = None
    if active and last_quoted is not None:
        blocks[last_quoted]['warnings'].append('UNCLOSED_AMENDMENT_QUOTE')


def parse_html(html: str, document_id: str, source_name: str = '') -> dict[str, Any]:
    sha = hashlib.sha256(html.encode('utf-8')).hexdigest()
    blocks = semantic_blocks(html)
    if not blocks:
        return {'document_id': document_id, 'source_name': source_name, 'source_sha256': sha,
                'parser_version': PARSER_VERSION, 'status': 'REJECTED',
                'reasons': ['EMPTY_SOURCE_CONTENT'], 'blocks': [], 'nodes': [],
                'stats': {'blocks': 0, 'nodes': 0, 'lossless_block_coverage': True, 'content_fidelity_verified':False}}
    for b in blocks:
        b['warnings'] = []
        b['label'] = None
        if b['kind'] != 'table':
            b['kind'], b['label'] = text_classify(b['text'])
    attached_starts = detect_attached_start(blocks)
    mark_quotes(blocks)
    nodes: list[dict[str, Any]] = []
    scope = 'main'
    # current ancestors keyed by scope/quotation mode; helps avoid accidental
    # cross-contamination of amended text and current document clauses.
    chains: dict[tuple[str,str], dict[str, str | None]] = {}
    current_instruction: str | None = None
    reasons: set[str] = set()
    scope_article_numbers: dict[str, set[str]] = {}

    def add_node(kind: str, label: str | None, block: dict[str, Any], parent: str | None, context: str, extra=None) -> str:
        node_id = f"{document_id}:{scope}:{context}:{block['block_index']:05d}"
        nodes.append({'node_id':node_id,'kind':kind,'label':label,'parent_id':parent,
                      'scope_id':scope,'context':context,'source_block_index':block['block_index'],
                      'text':block['text'],**(extra or {})})
        block['node_id'] = node_id
        return node_id

    for i,b in enumerate(blocks):
        if i in attached_starts:
            scope=f'attached_{i:05d}'
            reasons.add('MULTIPLE_DOCUMENT_SCOPES_DETECTED')
        quoted = bool(b.get('quoted_amendment'))
        context = 'quoted_amendment' if quoted else 'primary'
        chain = chains.setdefault((scope,context), {'part':None,'chapter':None,'section':None,'article':None,'clause':None})
        kind = b['kind']
        parent: str | None = None
        if b.get('amendment_instruction') and context=='primary':
            # Reset quoted hierarchy for each independent amendment item.
            quote_chain = chains.setdefault((scope,'quoted_amendment'), {'part':None,'chapter':None,'section':None,'article':None,'clause':None})
            quote_chain.update({'part':None,'chapter':None,'section':None,'article':None,'clause':None})
            parent=chain.get('article')
            current_instruction = add_node('amendment_instruction', b['label'], b, parent, context,
                                            {'target_expression': b['text']})
            continue
        if context == 'quoted_amendment':
            # The target parent is not resolved without source consolidation.
            quote_parent = current_instruction
            if not quote_parent and b.get('amendment_instruction_block') is not None:
                ref = blocks[b['amendment_instruction_block']].get('node_id')
                quote_parent = ref
            if not quote_parent:
                reasons.add('QUOTED_PROVISION_WITHOUT_INSTRUCTION')
            if kind in ('article','chapter','section','part'):
                parent = quote_parent
                nid=add_node(f'quoted_{kind}',b['label'],b,parent,context)
                if kind=='article':
                    chain['article']=nid;chain['clause']=None
                continue
            if kind=='clause_candidate':
                parent = chain['article'] or quote_parent
                nid=add_node('quoted_clause',b['label'],b,parent,context)
                chain['clause']=nid
                continue
            if kind=='point_candidate':
                parent=chain['clause'] or quote_parent
                add_node('quoted_point',b['label'],b,parent,context)
                if not chain['clause']:
                    reasons.add('QUOTED_POINT_PARENT_UNRESOLVED')
                continue
            parent=chain['clause'] or chain['article'] or quote_parent
            add_node('quoted_text',None,b,parent,context)
            continue
        # Primary document nodes:
        if kind=='part':
            nid=add_node('part',b['label'],b,None,context)
            chain.update({'part':nid,'chapter':None,'section':None,'article':None,'clause':None})
        elif kind=='chapter':
            nid=add_node('chapter',b['label'],b,chain['part'],context)
            chain.update({'chapter':nid,'section':None,'article':None,'clause':None})
        elif kind=='section':
            nid=add_node('section',b['label'],b,chain['chapter'] or chain['part'],context)
            chain.update({'section':nid,'article':None,'clause':None})
        elif kind=='article':
            parent=chain['section'] or chain['chapter'] or chain['part']
            nid=add_node('article',b['label'],b,parent,context)
            if b['label'] in scope_article_numbers.setdefault(scope,set()):
                reasons.add('DUPLICATE_ARTICLE_NUMBER_WITHIN_SCOPE')
            scope_article_numbers[scope].add(b['label'])
            chain['article']=nid;chain['clause']=None
        elif kind=='clause_candidate':
            # A clause may be an amendment-list item, not target article's clause.
            parent=chain['article']
            if not parent:
                reasons.add('CLAUSE_PARENT_UNRESOLVED')
            nid=add_node('clause_candidate',b['label'],b,parent,context)
            chain['clause']=nid
        elif kind=='point_candidate':
            parent=chain['clause']
            if not parent:
                reasons.add('POINT_PARENT_UNRESOLVED')
            add_node('point_candidate',b['label'],b,parent,context)
        else:
            # Keep preamble, headings, table and post-clause continuation.
            parent=chain['clause'] or chain['article'] or chain['section'] or chain['chapter'] or chain['part']
            add_node(kind,None,b,parent,context)
            if b['kind']=='table':
                reasons.add('TABLE_STRUCTURE_REQUIRES_MANUAL_REVIEW')

    for b in blocks:
        if b.get('warnings'):
            reasons.update(b['warnings'])
    block_indices=[n['source_block_index'] for n in nodes]
    coverage = (len(block_indices)==len(blocks) and sorted(block_indices)==list(range(len(blocks))))
    if not coverage:
        reasons.add('SOURCE_BLOCK_COVERAGE_FAILED')
    if any(n['kind'].startswith('quoted_') for n in nodes):
        reasons.add('AMENDMENT_CONSOLIDATION_NOT_VERIFIED')
    if any(n['kind'] in ('clause_candidate','point_candidate') for n in nodes):
        reasons.add('NUMERIC_HIERARCHY_REQUIRES_REVIEW')
    # Parent node IDs must resolve, remain within scope, and precede child nodes.
    node_map = {n['node_id']: n for n in nodes}
    for n in nodes:
        pid = n['parent_id']
        if pid is None:
            continue
        p = node_map.get(pid)
        if p is None or p['scope_id'] != n['scope_id'] or p['source_block_index'] >= n['source_block_index']:
            reasons.add('INVALID_PARENT_EDGE')
    # Continuation blocks are retained but their exact parent relationship is
    # a hypothesis until verified against the source.
    if not any(n['kind']=='article' for n in nodes):
        reasons.add('NO_PRIMARY_ARTICLE_DETECTED')
    # Conservative output: even with no warnings, v0.2 pilot cannot certify legal validity.
    status='NEEDS_REVIEW' if reasons else 'PROTOTYPE_UNVERIFIED'
    return {'document_id':document_id, 'source_name':source_name,'source_sha256':sha,
            'parser_version':PARSER_VERSION,'status':status,'reasons':sorted(reasons),
            'blocks':blocks,'nodes':nodes,
            'stats':{'blocks':len(blocks),'nodes':len(nodes),'lossless_block_coverage':coverage, 'content_fidelity_verified':False,
                     'node_types':dict(Counter(n['kind'] for n in nodes)),
                     'scopes':sorted({n['scope_id'] for n in nodes})}}


def process_zip(zip_path: Path, output_dir: Path, prior_diagnostics: Path | None=None) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    previous_by_sha = {}
    if prior_diagnostics and prior_diagnostics.exists():
        old=json.loads(prior_diagnostics.read_text(encoding='utf-8'))
        previous_by_sha={x['source_sha256']:str(x['document_id']) for x in old}
    report=[]
    with zipfile.ZipFile(zip_path) as z:
        entries=[x for x in z.infolist() if x.filename.lower().endswith(('.html','.htm')) and not x.is_dir()]
        if len(entries)>10000:
            raise ValueError('Too many HTML entries')
        for entry in sorted(entries,key=lambda v:v.filename):
            if entry.file_size>15*1024*1024:
                raise ValueError(f'HTML too large: {entry.filename}')
            raw=z.read(entry)
            digest=hashlib.sha256(raw).hexdigest()
            doc_id=previous_by_sha.get(digest, Path(entry.filename).stem)
            html=raw.decode('utf-8-sig',errors='replace')
            result=parse_html(html,doc_id,entry.filename)
            # Keep original ZIP-byte checksum separate from decoded-text hash.
            result['source_file_sha256']=digest
            (output_dir / f'{Path(entry.filename).stem}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            report.append({'document_id':doc_id,'source_file':entry.filename,'status':result['status'],
                           'reasons':result['reasons'],**result['stats']})
    summary={'parser_version':PARSER_VERSION,'documents':len(report),
             'status_counts':dict(Counter(x['status'] for x in report)),
             'reason_counts':dict(Counter(r for x in report for r in x['reasons'])),
             'documents_report':report}
    (output_dir/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    return summary


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--zip',type=Path,required=True)
    ap.add_argument('--output',type=Path,default=Path('legal_parser_v03_output'))
    ap.add_argument('--diagnostics',type=Path)
    args=ap.parse_args()
    r=process_zip(args.zip,args.output,args.diagnostics)
    print('DOCUMENTS:',r['documents'])
    print('STATUS:',r['status_counts'])
    print('REASONS:',r['reason_counts'])
    print('OUTPUT:',args.output)


if __name__=='__main__':
    main()
