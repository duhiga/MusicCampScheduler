#Works out which piece of music a group played, so that the same piece can be counted across different years.
#Music is typed in by hand and its ID changes every year, so "Oktett D803" and "Schubert Octet" have to be recognised by name.
import re
import unicodedata

#puts text into a plain form that the patterns below are written for: lower case, no accents or punctuation, and "Op. 77" as "op77"
def simplify(text):
    text = unicodedata.normalize('NFKD', text or '')
    text = ''.join(c for c in text if not unicodedata.combining(c)).lower().replace("'", '').replace('’', '')
    text = re.sub(r'[^a-z0-9]+', ' ', text)
    text = re.sub(r'\b(op|no|nr|k|d|bwv|h) (?=\d)', r'\1', text)
    text = re.sub(r'\bnr(?=\d)', 'no', text)
    text = re.sub(r'\b(oktett|octett)\b', 'octet', text)
    text = re.sub(r'\b(quart|quint|sext|sept|non)ett[oi]?\b', r'\1et', text)
    return text.strip()

#Pieces that turn up under more than one name: composer, title to show, and a pattern to find it in simplified text.
#For music from the library, the first match wins, so put the most specific first. Anything not in this list still counts, under its own name.
#To join two entries on the stats page that are really the same piece, add a line here.
WORKS = [(composer, title, re.compile(pattern)) for composer, title, pattern in [
    ('Albinoni', 'Adagio in G minor', r'albinoni? .*adagio'),
    ('Bach', 'The Art of Fugue', r'art of fugue|kunst der fuge'),
    ('Bach', 'Brandenburg Concerto No. 3', r'brandenburg (concerto )?(no)?3'),
    ('Bach', 'Brandenburg Concerto No. 6', r'brandenburg (concerto )?((no)?3 )?(no)?6'),
    ('Beethoven', 'Septet, Op. 20', r'beethoven septet'),
    ('Beethoven', 'Quintet for Piano and Winds, Op. 16', r'beethoven .*op16\b'),
    ('Beethoven', 'Wind Sextet, Op. 71', r'beethoven sextet op71'),
    ('Beethoven', 'Wind Octet, Op. 103', r'beethoven (wind )?octet'),
    ('Beethoven', 'Trio, Op. 87', r'beethoven (oboe )?trio( op87|$)'),
    ('Beethoven', 'String Quartets, Op. 18', r'beethoven string quartets? .*op18'),
    ('Beethoven', 'String Quartets, Op. 59, 74 and 95', r'beethoven string quartets? .*op59'),
    ('Beethoven', 'Late String Quartets', r'beethoven string quartets? .*op127'),
    ('Beethoven', 'Ländler for two violins and bass', r'beethoven .*landlerische'),
    ('Beethoven', 'Creatures of Prometheus Overture', r'prometheus'),
    ('Beethoven', 'Coriolan Overture', r'coriolan'),
    ('Berlioz', 'Symphonie fantastique', r'symphonies? fantastique'),
    ('Bizet', "L'Arlésienne", r'larles|farendole'),
    ('Borodin', 'String Quartet No. 2', r'borodin string quartet no2'),
    ('Brahms', 'Clarinet Quintet, Op. 115', r'brahms (weber )?clari\w* quintet'),
    ('Brahms', 'String Sextet No. 1, Op. 18', r'brahms .*sextet op18'),
    ('Brahms', 'String Sextet No. 2, Op. 36', r'brahms .*sextet op36'),
    ('Brahms', 'Horn Trio, Op. 40', r'brahms trio piano horn'),
    ('Brahms', 'Hungarian Dances', r'hungarian dances'),
    ('Copland', 'Fanfare for the Common Man', r'fanfare for the common man'),
    ('Corelli', 'Christmas Concerto', r'christmas concerto'),
    ('Dubois', 'Sinfonia da Camera', r'dubois sinfonia'),
    ('Dvořák', 'String Quartet No. 12, "American"', r'dvorak .*(op96|american)'),
    ('Dvořák', 'String Quintet No. 2, Op. 77', r'dvorak .*op77'),
    ('Dvořák', 'String Quintet No. 3, Op. 97', r'dvorak .*op97'),
    ('Dvořák', 'Wind Serenade, Op. 44', r'dvorak (wind )?serenade'),
    ('Dvořák', 'Serenade for Strings', r'dvorak string serenade'),
    ('Dvořák', 'Symphony No. 6', r'dvorak .*symphony 6'),
    ('Dvořák', 'Symphony No. 9, "New World"', r'new world'),
    ('Elgar', 'Harmony Music', r'elgar .*(six promenades|harmony music)|elgar four dances'),
    ('Elgar', 'Serenade for Strings', r'elgar serenade'),
    ('Françaix', 'Neuf pièces caractéristiques', r'francaix neuf'),
    ('Grieg', 'Holberg Suite', r'holberg'),
    ('Grieg', 'Norwegian Dances', r'norwegian dances'),
    ('Hofmann', 'Octet', r'hofmann octet'),
    ('Durey', 'Le Bestiaire', r'le bes(t|i)\w*|durey'),
    ('Mendelssohn', 'String Octet, Op. 20', r'mendelssohn .*octet'),
    ('Mozart', 'Clarinet Quintet, K. 581', r'mozart clarinet quintet'),
    ('Mozart', 'Horn Quintet, K. 407', r'mozart horn quintet'),
    ('Mozart', 'Quintet for Piano and Winds, K. 452', r'mozart (quintet k452|piano quintet)'),
    ('Mozart', 'Serenade No. 10, "Gran Partita"', r'k361|gran partita'),
    ('Mozart', 'Serenade No. 11, K. 375', r'mozart wind serenade (no)?11'),
    ('Mozart', 'Serenade No. 12, K. 388', r'mozart .*k388'),
    ('Mozart', 'Flute Quartets', r'mozart flute quartet'),
    ('Mozart', 'Oboe Quartet, K. 370', r'mozart oboe quartet'),
    ('Mozart', 'Kegelstatt Trio', r'kegelstatt'),
    ('Mozart', 'Symphony No. 41, "Jupiter"', r'\bjupiter\b|mozart (symphony )?(no)?41'),
    ('Mussorgsky', 'Night on Bald Mountain', r'bald mountain'),
    ('Nielsen', 'Wind Quintet, Op. 43', r'nielsen wind quintet'),
    ('Jacob', 'Old Wine in New Bottles', r'old wine in new'),
    ('Poulenc', 'Sextet', r'poulenc sextet'),
    ('Prokofiev', 'Classical Symphony', r'classical symphony'),
    ('Prokofiev', 'Peter and the Wolf', r'peter and the wolf'),
    ('Ravel', 'String Quartet', r'ravel (string )?quartet'),
    ('Reinecke', 'Octet', r'reinecke octet'),
    ('Rheinberger', 'Nonet', r'rheinberger nonet'),
    ('Schubert', 'Octet, D. 803', r'schubert octet'),
    ('Schubert', '"Trout" Quintet', r'\btrout\b'),
    ('Schubert', 'String Quintet in C, D. 956', r'schubert (cello quintet|string quintet)'),
    ('Schubert', 'String Quartets (incl. "Death and the Maiden")', r'death and the maiden|rosamunde quartet'),
    ('Schubert', 'Symphony No. 8, "Unfinished"', r'unfinished|schubert .*symphony no8'),
    ('Shostakovich', 'Piano Trio No. 2', r'shostakovich piano trio (no)?2'),
    ('Shostakovich', 'String Quartet No. 4', r'shostakovich string quartet (no)?4'),
    ('Shostakovich', 'String Quartet No. 8', r'shosta?\w* (string quartet (no)?|sq)8'),
    ('Shostakovich', 'String Quartet No. 9', r'shostakovich string quartet (no)?9'),
    ('Sibelius', 'Karelia Suite', r'karelia'),
    ('Spohr', 'Nonet', r'spohr nonet'),
    ('Strauss', 'Serenade for Winds, Op. 7', r'strauss serenade'),
    ('Strauss', 'Suite in B♭, Op. 4', r'strauss suite'),
    ('Tchaikovsky', 'Serenade for Strings', r'tchaik\w* (string )?serenade|tchaik\w* and suk serenades'),
    ('Tchaikovsky', 'Souvenir de Florence', r'souvenir de florence'),
    ('Tchaikovsky', 'Romeo and Juliet', r'tchaik.* romeo and juliet'),
    ('Tchaikovsky', 'Symphony No. 6, "Pathétique"', r'tchaik\w* 6\b|pathetique'),
    ('Tchaikovsky', '1812 Overture', r'\b1812\b'),
    ('Telemann', 'Tafelmusik Quartets', r'tafelmusik'),
    ('Vaughan Williams', 'Fantasia on a Theme by Thomas Tallis', r'thomas tallis'),
    ('Vaughan Williams', 'Greensleeves', r'greensleeves'),
    ('Vivaldi', 'Concerto for Four Violins', r'vivaldi concerto for 4 violins'),
    ('Wagner', 'Siegfried Idyll', r'sie?gfried idyll'),
]]

#Composers to look for in music that was written in by hand, where nothing says which word is the composer.
#A name on its own means that it is spelled as it sounds. Arnold isn't here, as "Arnold's music" was a camper's.
COMPOSERS = [(name, re.compile(r'\b(%s)\b' % pattern)) for name, pattern in [
    ('Albinoni', 'albinoni?'), ('Bach', '(?<!wf )bach|brandenburg'), ('Bartók', 'bartok'), ('Beach', 'beach'), ('Beethoven', 'beethoven'),
    ('Beliczay', 'beliczay'), ('Berlioz', 'berlioz|symphonies fantastique|symphonie fantastique'), ('Bizet', 'bizet'), ('Boccherini', 'boccherini'),
    ('Borodin', 'borodin'), ('Brahms', 'brahms'), ('Breval', 'breval'), ('Britten', 'britten'), ('Bruch', 'bruch'), ('Copland', 'copland|fanfare for the common man'),
    ('Debussy', 'debussy'), ('Devienne', 'devienne'), ('Donizetti', 'donizettis?'), ('Dubois', 'dubois'), ('Dvořák', 'dvorak'), ('Elgar', 'elgars?'),
    ('Enescu', 'enescu'), ('Farrenc', 'farrenc'), ('Françaix', 'francaix'), ('Fucik', 'fucik'), ('Gabrieli', 'gabriell?i'), ('Gluck', 'gluck'), ('Gounod', 'gounod'),
    ('Grieg', 'grieg'), ('Handel', 'handel'), ('Haydn', 'haydn|hyden'), ('Hindemith', 'hindemith'), ('Holst', 'holst'), ('Janáček', 'janacek'),
    ('Järnefelt', 'jarnefeldt?'), ('Kodály', 'kodaly'), ('Krommer', 'krommer'), ('Kummer', 'kummer'), ('Mendelssohn', 'mendelssohn'), ('Mozart', 'mozarts?'),
    ('Mussorgsky', 'mussorgsky'), ('Nielsen', 'nielsens?'), ('Offenbach', 'offenbach|orpheus in underworld'), ('Palestrina', 'palestrina'), ('Poulenc', 'poulenc'),
    ('Prokofiev', 'prokofiev|peter and the wolf'), ('Rachmaninoff', 'rachmanino(ff|v)|rach'), ('Ravel', 'ravels?'), ('Reicha', 'reicha'), ('Reinecke', 'reinecke'),
    ('Respighi', 'respighi|il tramonto'), ('Rheinberger', 'rheinberger'), ('Rossini', 'rossini'), ('Salieri', 'salieri'), ('Schubert', 'schubert'),
    ('Schumann', 'schumann'), ('Sculthorpe', 'sculthorpe'), ('Shostakovich', 'shostakovich|shosty'), ('Sibelius', 'sibelius|finlandia'), ('Spohr', 'spohr'),
    ('Stamitz', 'stamitz'), ('Strauss', 'strauss'), ('Stravinsky', 'stravinsky'), ('Suk', 'suk'), ('Tchaikovsky', 'tchaik|tchaikovsky|swan lake|sleeping beauty'),
    ('Telemann', 'telemann'), ('Varèse', 'varese'), ('Vaughan Williams', 'vaugh[ae]n williams|vaughen williams'), ('Verdi', 'verdi'), ('Vivaldi', 'vivaldi'),
    ('Wagner', 'wagner|flying dutchman'), ('Weber', '(?<!von )weber'),
]]
#people write symphonies as "Dvorak 8" or "Beethoven Symphony no. 1"
SYMPHONIES = {'Beethoven': 9, 'Brahms': 4, 'Dvořák': 9, 'Haydn': 104, 'Mozart': 41, 'Nielsen': 6, 'Rachmaninoff': 3, 'Schubert': 9, 'Schumann': 4, 'Sibelius': 7, 'Tchaikovsky': 5}

#the composer of something in the music library, as a surname
def composername(composer):
    plain = simplify(composer)
    if plain in ('bach wf', 'w f bach', 'wf bach'):
        return 'W. F. Bach'
    if plain in ('', 'various') or re.match(r'(var|trad)\b', plain):
        return None
    #a different Weber
    if 'von weber edmund' in plain:
        return 'Edmund von Weber'
    if re.match(r'vaugh[a-z]* williams', plain):
        return 'Vaughan Williams'
    name = re.split(r'\s+arr\b|\s*\(|/', composer.strip(), flags=re.I)[0].split(',')[0].strip()
    name = re.sub(r'\s+([A-Z]\.? ?)+$', '', name)    #Bach J S
    for known, pattern in COMPOSERS:
        if pattern.search(simplify(name)):
            return known
    return name or None

#Returns the pieces, as a list of (composer, title), and the composers that a group played.
#Music in the library is one piece. Music that was written in can be several, or say nothing useful, like "Ask Ed".
#The name of the group is only used if the music doesn't tell us anything, as many groups are just called "Spohr Nonet".
def identify(composer, musicname, writein, groupname):
    if composer or musicname:
        name = composername(composer or '')
        text = simplify('%s %s' % (name or '', musicname))
        for known, title, pattern in WORKS:
            if pattern.search(text):
                return [(known, title)], [known]
        title = re.sub(r'\s+', ' ', musicname or '').strip()
        return ([(name, title)] if title else []), ([name] if name else [])
    for source in (writein, groupname):
        text = simplify(source)
        works = [(known, title) for known, title, pattern in WORKS if pattern.search(text)]
        composers = [known for known, pattern in COMPOSERS if pattern.search(text)]
        for known, pattern in COMPOSERS:
            if known in SYMPHONIES:
                for match in re.finditer(r'(?:%s) (?:symphony )?(?:no)?(\d+)\b' % pattern.pattern, text):
                    number = int(match.groups()[-1])
                    if 0 < number <= SYMPHONIES[known]:
                        works.append((known, 'Symphony No. %d' % number))
        composers = list(dict.fromkeys(composers + [w[0] for w in works]))
        if composers:
            return list(dict.fromkeys(works)), composers
    return [], []

#the same piece always has the same key, even if the library has it with different punctuation
def workkey(work):
    return simplify('%s %s' % (work[0] or '', work[1]))
