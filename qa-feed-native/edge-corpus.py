import json, random, struct, sys
from pathlib import Path

work=Path(sys.argv[1])
fi=(work/'edge.bin').open('wb')
labels=(work/'edge.jsonl').open('w', encoding='utf-8')

def add(label, s):
    if isinstance(s,str): s=s.encode('utf-8')
    fi.write(struct.pack('<I', len(s))); fi.write(s)
    labels.write(json.dumps([label, s.decode('utf-8','replace')], ensure_ascii=True)+'\n')

sfx="</item></channel></rss>"
pfx="<rss><channel><item>"
valid_enclosure='<enclosure sparkle:version="1" sparkle:os="linux-x64" url="sample" length="1" sparkle:edSignature="'+'A'*86+'=="'
marks=['\u0301','\u0315','\u0345','\u034f','\u0488','\u05b0','\u0600','\u06dd','\u070f','\u0890','\u0903','\u0b4d','\u0e33','\u115f','\u180b','\u200b','\u200c','\u200d','\u202f','\u2060','\u20e3','\uaa29','\ufe0f','\ufeff','\U00011f02','\U0001d165','\U0001f170','\U0001f1e6','\U0001f3fc','\U000e0001','\U000e0061','\U000e0100','\r','\n','\r\n','\0','\u0085',' ','K','ẛ','é','😀']
for m in marks:
 for seed in ['<a x="f"/>','<a x=\'f\'></a>','<a>x&amp;n</a>','<!--x-->','<?x?>','<![CDATA[x]]>','<a x="&amp;"/>','<a x="&#x0;"/>','<a x="&#-0;"/>','<a:f x-b="a"/>','<a/>\n','<𑼂a></𑼂a>','<abc a="\ufeff\ufffe"/>']:
  for i in range(len(seed)+1): add(f'mark U+{ord(m[0]):x} at {i}', seed[:i]+m+seed[i:])
 for x in ('\u0301e','é','é\uaaa9','🅰️','12','0᷌','_𑼂','déjà'):
  add('matching markup key', pfx+valid_enclosure+' '+x+m+'="𝄞" foo="&lt;"/>'+sfx)
  add('matching raw notes', pfx+valid_enclosure+'/><description>\ufeff'+x+m+'</description><sparkle:minimumSystemVersion>'+m+'11.0'+m+'</sparkle:minimumSystemVersion>'+sfx)
  add('with marker in CDATA/description', pfx+valid_enclosure+'/><description>'+x+m+'<![CDATA['+m+x+']]>text<tag>inner</tag>tail</description>'+sfx)
  add('entity with marker', pfx+valid_enclosure+'/><description>x&amp'+m+'; &#x'+m+'61; \t'+m+'</description>'+sfx)
  add('attribute canonical duplication', f'<a {x+m}="1" {x+m}="2"/>')
  add('canonical close', f'<{x+m}></{x+m}>')

rng=random.Random(995657)
for i in range(12000):
    a,b,c=(rng.choice(marks) for _ in range(3))
    tag=rng.choice(['a','9','é','\u05B0','𝟾','界','\u0345','𑼂','ä','𝔄','\U0001f170','\u200b','e\u0301','\U0001f1e6'])
    payload=rng.choice([pfx+valid_enclosure+f' {tag+a}="{b+c}"/><description>{a} &amp;{b} <!CDATA{c} </description>'+sfx,
       f'<{tag+a+b} {tag+c}="{a}" \t></{tag+a+b}>',
       f'<{tag+c} {tag+c}="{a}" {tag+a}="{b}"/>',
       f'<!--{a} -->{b}<a><![CDATA[{c}]]></a>',
       pfx+valid_enclosure+f' {tag}="{a}&amp;{b}"/><description>{a} &amp;{c} <![CDATA[{b}]]> {c}</description>'+sfx])
    add(f'generated mark interactions {i}',payload)

fi.close(); labels.close()
