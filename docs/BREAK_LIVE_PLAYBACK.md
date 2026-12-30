# Break Generator — lecture en direct

Quand une boucle joue, un changement de BPM, Gate, Mono choke, Tail (Cut,
Reverse, Ping-pong), ou une nouvelle generation ne l'interrompt pas pendant
les calculs. Les quatre parametres de rendu ne regenerent aucun evenement du
pattern : memes hits, seed, ancres, verrous, pitch et slices. Les changements
rapides sont regroupes (200 ms), puis le rendu le plus recent prend le relais.
Seq. max et Sequence role lock sont des contraintes du prochain Generate,
sans effet sur la boucle courante. A l'arret, les nouveaux reglages sont
appliques a la prochaine lecture ou export, sans demarrage automatique. Le dernier tempo/pattern demande remplace
les resultats intermediaires obsoletes. La plage de steps reste la meme dans la
mesure ou elle existe dans le nouveau pattern (bornes limitees si celui-ci est
plus court).

Au moment du remplacement, la position musicale est mesuree avec le BPM
reellement entendu, puis convertie au nouveau BPM dans la meme boucle. Le WAV
rendu est tourne en memoire au cadre PCM correspondant ; seul le flux de
lecture est tourne. Le fichier source, le rendu normal et les exports ne sont
pas modifies. Le playhead continue depuis cette position.

SDL_mixer utilise un seul flux de musique : le chargement du flux en memoire
et le fondu d'entree de 5 ms reduisent le saut, mais ne garantissent pas une
transition simultanee ou sans interruption au niveau de chaque echantillon.
Le nouveau tempo prend effet quand le nouveau rendu est disponible, pas pendant
le calcul. Stop et la prise de possession du lecteur par un autre module
annulent toute bascule live tardive. Une ecoute ponctuelle d'un hit n'est pas
transformee en boucle.
