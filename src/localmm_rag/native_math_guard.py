"""Bounded independent OMML/TeX structure witness, never a symbolic truth test.

Support plain symbols, fractions, scripts, square roots and delimiters. Unknown
constructs pause DOCX import instead of declaring formula preservation from a
node count. Original OMML, TeX and PDF are still retained for visual review.
"""
import re
import unicodedata

M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
GREEK={name:chr(0x3b1+i) for i,name in enumerate(('alpha','beta','gamma','delta','epsilon','zeta','eta','theta','iota','kappa','lambda','mu','nu','xi','omicron','pi','rho'))}
GREEK.update(dict(zip(('sigma','tau','upsilon','phi','chi','psi','omega'),map(chr,range(0x3c3,0x3ca)))))
GREEK.update({name.title():value.upper() for name,value in list(GREEK.items())})
GREEK.update(varepsilon='ϵ',vartheta='ϑ',varphi='ϕ',varrho='ϱ',varsigma='ς',varpi='ϖ')
SYMBOLS={**GREEK,'partial':'∂','nabla':'∇','times':'×','cdot':'⋅','pm':'±','mp':'∓',
    'le':'≤','leq':'≤','ge':'≥','geq':'≥','ne':'≠','neq':'≠','infty':'∞',
    'langle':'⟨','rangle':'⟩','vert':'|','lvert':'|','rvert':'|','ldots':'…'}
FORMAT=frozenset(('mathrm','mathbf','mathit','mathsf','mathtt','text','textrm','boldsymbol'))


def _chars(value):
    value=unicodedata.normalize('NFC',value).replace('−','-')
    return tuple(c for c in value if not c.isspace())


def _items(atom):
    return atom[1] if isinstance(atom,tuple) and atom and atom[0]=='__group__' else (atom,)


def _sequence(items):
    result=[]
    for item in items:result.extend(_items(item))
    return tuple(result)


def _script(base,kind,value):
    if isinstance(base,tuple) and base and base[0] in ('sub','sup') and base[0]!=kind:
        return ('subsup',base[1],value if kind=='sub' else base[2],value if kind=='sup' else base[2])
    return (kind,_items(base),value)


def tex_witness(text):
    position=0
    def whitespace():
        nonlocal position
        while position<len(text) and text[position].isspace():position+=1
    def sequence(stop=None):
        nonlocal position
        result=[]
        while True:
            whitespace()
            if position>=len(text):
                if stop:raise ValueError('Unclosed native math group')
                return _sequence(result)
            if stop and text[position]==stop:
                position+=1;return _sequence(result)
            if text[position] in ('}',']') and stop:raise ValueError('Mismatched native math group')
            item=atom()
            if item is None:continue
            whitespace()
            while position<len(text) and text[position] in ('_','^'):
                kind='sub' if text[position]=='_' else 'sup';position+=1
                value=atom()
                if value is None:raise ValueError('Missing native math script')
                item=_script(item,kind,_items(value));whitespace()
            result.append(item)
    def atom():
        nonlocal position
        whitespace()
        if position>=len(text):raise ValueError('Missing native math operand')
        char=text[position];position+=1
        if char=='{':return ('__group__',sequence('}'))
        if char=='\\':
            match=re.match(r'[A-Za-z]+|.',text[position:],re.S)
            if not match:raise ValueError('Invalid native math command')
            name=match.group();position+=len(name)
            if name.isspace() or name in (',',';',':','!','quad','qquad','enspace','thinspace','left','right'):return None
            if name in ('frac','dfrac','tfrac'):
                top=atom();bottom=atom()
                if top is None or bottom is None:raise ValueError('Missing native fraction operand')
                return ('frac',_items(top),_items(bottom))
            if name=='sqrt':
                whitespace();degree=()
                if position<len(text) and text[position]=='[':position+=1;degree=sequence(']')
                value=atom()
                return ('sqrt',degree,_items(value))
            if name in FORMAT:return atom()
            if name in SYMBOLS:return ('__group__',_chars(SYMBOLS[name]))
            if name in ('sin','cos','tan','log','ln','exp'):return ('__group__',_chars(name))
            if name in ('{','}','|','%','#','&','$','_'):return name
            raise ValueError('Untested TeX construct; convert DOCX to PDF: '+name)
        if char in ('_','^','}'):raise ValueError('Native math operand/group unsupported')
        return '-' if char=='−' else char
    result=sequence()
    return result


def omml_witness(node):
    """Interpret only explicit supported structural objects, not font layout."""
    def field(parent,name):
        child=parent.find(M+name)
        if child is None:raise ValueError('Missing original OMML '+name)
        return visit(child)
    def visit(element):
        tag=element.tag.removeprefix(M)
        if not element.tag.startswith(M):return ()
        if tag.endswith('Pr') or tag in ('ctrlPr','argPr','argSz','brk'):return ()
        if tag=='t':return _chars(element.text or '')
        if tag=='f':return (('frac',field(element,'num'),field(element,'den')),)
        if tag=='sSub':return (('sub',field(element,'e'),field(element,'sub')),)
        if tag=='sSup':return (('sup',field(element,'e'),field(element,'sup')),)
        if tag=='sSubSup':return (('subsup',field(element,'e'),field(element,'sub'),field(element,'sup')),)
        if tag=='rad':
            degree=element.find(M+'deg');hidden=element.find(M+'radPr/'+M+'degHide')
            hide=hidden is not None and hidden.attrib.get(M+'val') in ('1','true','on')
            return (('sqrt',() if hide or degree is None else visit(degree),field(element,'e')),)
        if tag=='d':
            props=element.find(M+'dPr')
            def delimiter(name,default):
                child=props.find(M+name) if props is not None else None
                return child.attrib.get(M+'val',default) if child is not None else default
            values=[visit(child) for child in element if child.tag==M+'e'];content=[]
            for i,value in enumerate(values):
                if i:content.extend(_chars(delimiter('sepChr','|')))
                content.extend(value)
            return _chars(delimiter('begChr','('))+tuple(content)+_chars(delimiter('endChr',')'))
        if tag in ('oMath','oMathPara','r','num','den','e','sub','sup','deg'):
            return tuple(item for child in element for item in visit(child))
        raise ValueError('Untested OMML object; convert DOCX to PDF: '+tag)
    return visit(node)
