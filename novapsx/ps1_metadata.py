# SPDX-License-Identifier: GPL-3.0-only
"""PS1-only metadata index. No ROM reads, fuzzy guesses or firmware downloads."""
from __future__ import annotations
import calendar
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import tempfile
import time
import unicodedata
from urllib.request import Request, urlopen
from . import __version__
from .games import Game

SOURCE_URL = 'https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/developer/Sony%20-%20PlayStation.dat'
ALIASES_URL = 'https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/redump/Sony%20-%20PlayStation.dat'
SOURCE_NAME = 'Libretro / PSX Data Center'
MAX_BYTES = 12 * 1024 * 1024
SERIAL = re.compile(r'\b(S[CL][A-Z]{2})[-_ .]?(\d{3})[._ -]?(\d{2})\b',re.I)
REGIONS = {'europe','usa','japan','germany','france','spain','italy','uk','australia','world','korea','asia'}
TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"|([()])|([^\s()"]+)')


def serials(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(f'{a.upper()}-{b}{c}' for a,b,c in SERIAL.findall(value)))


def territory(value: str) -> str:
    for tag in re.findall(r'\(([^)]+)\)',value):
        if tag.casefold() in REGIONS:return tag.casefold()
    return ''


def title_key(value: str) -> str:
    def tag(match):
        text=match.group(1).strip().casefold()
        if (text in REGIONS or re.fullmatch(r'(?:disc|disk)\s*\d+.*',text)
                or re.fullmatch(r'(?:rev|v|version)\s*[\d.]+',text)
                or re.fullmatch(r'[a-z]{2}(?:,[a-z]{2})*',text)):
            return ' '
        return match.group(0)
    value=re.sub(r'\(([^)]+)\)',tag,value)
    value=SERIAL.sub(' ',value)
    value=unicodedata.normalize('NFKD',value.casefold())
    value=''.join(c for c in value if not unicodedata.combining(c))
    value=re.sub(r'[^a-z0-9]+',' ',value).strip()
    # Redump commonly puts the article after the title.
    parts=value.split()
    if parts and parts[-1]=='the':parts=['the',*parts[:-1]]
    return ' '.join(parts)


def dat_records(text: str):
    """Read top-level game fields; ROM hashes/ROM filenames are not game titles."""
    tokens=iter(TOKEN.finditer(text));record=None;depth=0;key=None
    for match in tokens:
        value=(re.sub(r'\\(["\\])',r'\1',match.group(1)) if match.group(1) is not None
               else match.group(2) or match.group(3))
        if match.group(2)=='(':
            depth+=1
            if depth==1 and key=='game':record={}
            key=None;continue
        if match.group(2)==')':
            if depth==1 and record is not None:
                yield record;record=None
            depth-=1
            if depth<0:raise ValueError('Ungültige PS1-Datenbank.')
            key=None;continue
        if key is None:key=value
        else:
            if depth==1 and record is not None:record[key]=value
            key=None
    if depth:raise ValueError('Unvollständige PS1-Datenbank.')


def convert(raw: dict) -> dict:
    name=str(raw.get('name') or raw.get('comment') or '').strip()
    if not name:return {}
    values={'title':name,'cover_titles':[name]}
    for src,dst in (('developer','developer'),('publisher','publisher'),('genre','genre'),('description','description')):
        value=str(raw.get(src) or '').strip()
        if value:values[dst]=value[:8000 if dst=='description' else 300]
    year=str(raw.get('releaseyear') or '')
    if year.isdigit() and 1994<=int(year)<=2100:
        values['year']=int(year)
        month=str(raw.get('releasemonth') or '');day=str(raw.get('releaseday') or '')
        if month.isdigit() and day.isdigit() and 1<=int(month)<=12 and 1<=int(day)<=calendar.monthrange(int(year),int(month))[1]:
            values['release_date']=f'{int(year):04d}-{int(month):02d}-{int(day):02d}'
    players=str(raw.get('users') or '').strip()
    if players.isdigit() and 1<=int(players)<=8:values['players']=int(players)
    ids=serials(str(raw.get('serial') or ''))
    if ids:values['serial']=' / '.join(ids)
    region=territory(name)
    if region:
        values['territory']=region
        values['region']='NTSC-U' if region=='usa' else ('NTSC-J' if region=='japan' else ('PAL' if region in {'europe','germany','france','spain','italy','uk','australia'} else ''))
    return values


@dataclass(frozen=True)
class Match:
    status: str
    values: dict
    candidates: tuple[str, ...] = ()


class PS1MetadataIndex:
    def __init__(self, records):
        self.names=defaultdict(list);self.ids=defaultdict(list);self.alias_names=defaultdict(list);self.count=0
        for record in records:
            entry=convert(record)
            if not entry:continue
            self.count+=1
            self.names[title_key(entry['title'])].append(entry)
            for serial in serials(entry.get('serial','')):self.ids[serial].append(entry)

    @classmethod
    def from_dat(cls,text):
        index=cls(dat_records(text))
        if not index.count:raise ValueError('Keine PS1-Spieldaten gefunden.')
        return index

    def match(self,game: Game) -> Match:
        candidates=[]
        identifiers=serials(game.path.stem)
        if identifiers:
            for identifier in identifiers:candidates.extend(self.ids.get(identifier,()))
            # An explicit unknown identifier must not fall back to a similar title.
            if not candidates:return Match('unmatched',{})
        else:
            aliases=list(self.alias_names.get(title_key(game.path.stem),()))
            region=territory(game.path.stem)
            if region:aliases=[a for a in aliases if territory(a['name'])==region]
            if aliases:
                for alias in aliases:
                    for identifier in serials(alias.get('serial','')):
                        for entry in self.ids.get(identifier,()):
                            candidates.append(dict(entry,title=alias['name'],cover_titles=[alias['name']]))
            if not candidates:candidates=list(self.names.get(title_key(game.path.stem),()))
            if not candidates:candidates=list(self.names.get(title_key(game.title),()))
            if region:candidates=[c for c in candidates if territory(c['title'])==region]
        if not candidates:return Match('unmatched',{})
        exact=[c for c in candidates if c['title'].casefold()==game.path.stem.casefold()]
        if exact:candidates=exact
        # Multiple discs/revisions may be folded only if their actual details agree.
        fields=('year','release_date','genre','developer','publisher','players','region','description')
        signatures={tuple(c.get(field) for field in fields) for c in candidates}
        names=tuple(dict.fromkeys(c['title'] for c in candidates))
        if len(signatures)>1:return Match('ambiguous',{},names[:20])
        values=dict(candidates[0]);values['cover_titles']=list(names[:8])
        if len({c.get('serial') for c in candidates})>1:values.pop('serial',None)
        values['source_title']=values['title']
        if not identifiers and not territory(game.path.stem):
            # A title alone does not establish the ROM's region. Do not change
            # emulator region/BIOS selection using a guessed regional edition.
            for field in ('region','serial','territory','release_date'):values.pop(field,None)
        return Match('matched',values,names[:20])

    def add_aliases(self,text):
        for raw in dat_records(text):
            name=raw.get('name','')
            if name and serials(raw.get('serial','')):
                self.alias_names[title_key(name)].append({'name':name,'serial':raw['serial']})


class MetadataCancelled(RuntimeError):
    pass


def _download(url, deadline, cancel=lambda: False):
    if cancel():raise MetadataCancelled()
    request=Request(url,headers={'User-Agent':f'NovaPSX/{__version__}'})
    chunks=[];size=0
    with urlopen(request,timeout=3) as response:
        while size<=MAX_BYTES:
            if cancel():raise MetadataCancelled()
            if time.monotonic()>deadline:raise OSError('Download-Zeitlimit')
            chunk=response.read(min(65536,MAX_BYTES+1-size))
            if not chunk:break
            chunks.append(chunk);size+=len(chunk)
    if size>MAX_BYTES:raise ValueError('PS1-Datenbank zu groß.')
    return b''.join(chunks)


def _cache_bytes(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as file:
        temporary=Path(file.name)
        try:file.write(payload);file.flush();temporary.replace(path)
        finally:temporary.unlink(missing_ok=True)


def load_metadata_index(cache: Path, *, refresh=False, cancel=lambda: False) -> PS1MetadataIndex:
    """One shared data download, then offline matching for the whole library."""
    path=cache/'ps1-details.dat'
    aliases_path=cache/'ps1-aliases.dat'
    index=None
    if path.is_file() and not refresh:
        try:
            if path.stat().st_size<=MAX_BYTES:index=PS1MetadataIndex.from_dat(path.read_text('utf-8'))
        except (OSError,ValueError,UnicodeError):pass
    deadline=time.monotonic()+90
    try:
        if index is None:
            payload=_download(SOURCE_URL,deadline,cancel)
            index=PS1MetadataIndex.from_dat(payload.decode('utf-8-sig'))
            _cache_bytes(path,payload)
            provenance={'source':SOURCE_NAME,'url':SOURCE_URL,'sha256':hashlib.sha256(payload).hexdigest(),'downloaded_at':int(time.time())}
            _cache_bytes(cache/'source.json',(json.dumps(provenance,indent=2)+'\n').encode())
        if refresh or not aliases_path.is_file():
            try:
                payload=_download(ALIASES_URL,deadline,cancel)
                # Validate before replacing a previously usable alias cache.
                if not any('serial' in r for r in dat_records(payload.decode('utf-8-sig'))):raise ValueError('Keine PS1-Spielkennungen.')
                _cache_bytes(aliases_path,payload)
            except (OSError,ValueError,UnicodeError):pass
        if aliases_path.is_file() and aliases_path.stat().st_size<=MAX_BYTES:
            try:index.add_aliases(aliases_path.read_text('utf-8-sig'))
            except (OSError,ValueError,UnicodeError):pass
        return index
    except (OSError,ValueError,UnicodeError):
        # Failed refresh never destroys a usable offline database.
        if path.is_file() and path.stat().st_size<=MAX_BYTES:
            return PS1MetadataIndex.from_dat(path.read_text('utf-8'))
        raise RuntimeError('PS1-Spieldaten nicht verfügbar. Vorhandene Daten bleiben erhalten.') from None


def ordered_games(games, catalog, mode='year'):
    def key(game):
        year=catalog.record(game).get('metadata',{}).get('year')
        valid=isinstance(year,int) and not isinstance(year,bool) and 1994<=year<=2100
        return (0 if valid else 1,year if valid else 9999,game.title.casefold(),str(game.path))
    return sorted(games,key=key if mode=='year' else lambda g:(g.title.casefold(),str(g.path)))
