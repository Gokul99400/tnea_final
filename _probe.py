import re, sys
sys.path.insert(0,'.')
import chatbot
# copy of the exact expressions from classify_query_intent
import inspect
src = inspect.getsource(chatbot.classify_query_intent)
print('SOURCE LINE 884:', repr(src.splitlines()[3]))
pat = re.search(r're.search\((r"[^"]*"|\"[^\"]*\"|\'[^\']*\')\)', src.splitlines()[3])
print('PATTERN RAW:', pat.group(1) if pat else None)
t='show colleges near chennai'
for raw in [r'\\b(compare|versus|vs)\\b', r'\\b(show|list|any|what branches|which branches)\\b', r'\b(show|list|any|what branches|which branches)\b']:
    print(repr(raw), 'len=', len(raw), 'match=', bool(re.search(raw, t)))
