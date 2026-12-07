import raw from '../data/villes_coords.json';

/** Coordonnées d'une ville, telles que stockées dans villes_coords.json. */
export type VilleCoords = { lat: number; lon: number };

/**
 * Le JSON est généré par script et n'a pas de signature d'index : on type
 * l'objet une seule fois ici (slugs de villes) plutôt qu'à chaque accès.
 */
export const coords = raw as Record<string, VilleCoords>;
