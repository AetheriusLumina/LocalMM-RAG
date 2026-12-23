"""Explicit UTF-8 artifact formats; creation never overwrites prior evidence."""
import json


def write_artifact(path, value):
    if path.suffix.lower() == '.md':
        if not isinstance(value, str): raise TypeError('Markdown requires text')
        if unwrap_markdown(value) != value: raise ValueError('Markdown was encoded as a JSON string')
        content = value
    elif path.suffix.lower() == '.json':
        if not isinstance(value, (dict, list)): raise TypeError('JSON artifact requires object or array')
        content = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    else:
        raise ValueError('Unsupported artifact extension')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(content)


def unwrap_markdown(text):
    # Decode the whole string exactly once; never replace literal code escapes.
    try: decoded = json.loads(text)
    except json.JSONDecodeError: return text
    return decoded if isinstance(decoded, str) else text


def validate_artifact(path):
    text = path.read_text(encoding='utf-8-sig')
    if path.suffix.lower() == '.md' and unwrap_markdown(text) != text:
        raise ValueError('JSON string disguised as Markdown')
    if path.suffix.lower() == '.json' and not isinstance(json.loads(text), (dict, list)):
        raise ValueError('JSON artifact is double encoded or has wrong root type')
    return True
