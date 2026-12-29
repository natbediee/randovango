// Comparer des noms de villes, à l'étape 1 : un accent, un tiret ou une lettre oubliés ne doivent pas faire manquer
// la ville. Ces fonctions ne touchent pas à la page ; step1_city.js s'en sert pour sa recherche.

// Le nom d'une ville sans majuscules, accents, tirets, apostrophes ni espaces : « Saint-Aignan », « saint aignan »
// et « SAINT AIGNAN » donnent tous « saintaignan ».
function cityKey(name) {
    return name.toLowerCase()
        .replace(/œ/g, 'oe')               // « œ » est une seule lettre, que normalize ne sépare pas
        .normalize('NFD')                  // sépare chaque lettre de son accent : « é » devient « e » + accent
        .replace(/[^a-z0-9]/g, '');        // ne garde que les lettres simples et les chiffres
}

// Combien de lettres séparent deux noms : une lettre oubliée, en trop ou changée compte pour 1.
// « quibron » et « quiberon » : 1. C'est la distance de Levenshtein, le calcul classique des correcteurs.
function lettersApart(first, second) {
    // previous[j] : le nombre de changements pour passer du début de `first` aux j premières lettres de `second`.
    let previous = Array.from({ length: second.length + 1 }, (_, j) => j);
    for (let i = 1; i <= first.length; i++) {
        const current = [i];
        for (let j = 1; j <= second.length; j++) {
            const changed = previous[j - 1] + (first[i - 1] === second[j - 1] ? 0 : 1);
            current.push(Math.min(changed, previous[j] + 1, current[j - 1] + 1));
        }
        previous = current;
    }
    return previous[second.length];
}

// Deux noms (déjà passés par cityKey) se ressemblent-ils assez pour une faute de frappe ? Plus le nom est court, moins
// on accepte d'écart : à deux lettres près, « albi » ressemblerait à « alès ».
function isCloseName(typed, name) {
    const allowed = typed.length >= 8 ? 2 : typed.length >= 4 ? 1 : 0;
    // Des longueurs trop différentes suffisent à dire non : pas besoin de comparer les lettres de 1 300 villes.
    if (Math.abs(typed.length - name.length) > allowed) return false;
    return lettersApart(typed, name) <= allowed;
}
