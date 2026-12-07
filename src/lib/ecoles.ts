import ecolesData from '../data/ecoles.json';

/**
 * Annuaire des établissements Montessori.
 *
 * `ecoles.json` est une liste plate : chaque entrée appartient à une ville via
 * `slug_ville`, mais n'a pas d'identifiant lisible. Ce module fabrique un slug
 * d'URL stable et unique **par ville** pour chaque établissement, afin que
 * `/ecoles/<ville>/<etablissement>/` ne dépende jamais de l'ordre du fichier.
 *
 * Règle de slugification :
 * 1. `slugify(nom)` (accents retirés, ponctuation -> tirets).
 * 2. Si deux établissements d'une même ville produisent le même slug (6 écoles
 *    portent le nom « Ecole maternelle Maria Montessori » en France), on suffixe
 *    avec un hash court de `osm_id` : stable quand des données sont ajoutées ou
 *    retirées, contrairement à une numérotation `-2`, `-3`.
 */

export interface Etablissement {
  osm_id: string;
  nom: string;
  ville: string;
  code_postal: string;
  adresse: string;
  site: string;
  amenity: string;
  slug_ville: string;
  description_ia: string;
  avantages: string[];
}

export interface EtablissementSlugue extends Etablissement {
  slug: string;
}

const ALL = ecolesData as Etablissement[];

export function slugify(value: string): string {
  return value
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .toLowerCase();
}

function shortHash(value: string): string {
  let hash = 5381;
  for (let i = 0; i < value.length; i++) hash = ((hash << 5) + hash + value.charCodeAt(i)) | 0;
  return Math.abs(hash).toString(36).slice(0, 6);
}

function buildIndex(): Map<string, EtablissementSlugue[]> {
  const groups = new Map<string, Etablissement[]>();
  for (const e of ALL) {
    const key = `${e.slug_ville}/${slugify(e.nom)}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(e);
  }

  const byVille = new Map<string, EtablissementSlugue[]>();
  for (const [key, list] of groups) {
    const slugVille = key.split('/')[0];
    const base = slugify(list[0].nom);
    const slugged = list.map((e) => ({
      ...e,
      slug: list.length === 1 ? base : `${base}-${shortHash(e.osm_id)}`,
    }));
    if (!byVille.has(slugVille)) byVille.set(slugVille, []);
    byVille.get(slugVille)!.push(...slugged);
  }

  for (const list of byVille.values()) list.sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
  return byVille;
}

const INDEX = buildIndex();

export function etablissementsDeVille(slugVille: string): EtablissementSlugue[] {
  return INDEX.get(slugVille) ?? [];
}

export function allEtablissements(): EtablissementSlugue[] {
  return [...INDEX.values()].flat();
}

export function urlEtablissement(e: EtablissementSlugue): string {
  return `/ecoles/${e.slug_ville}/${e.slug}/`;
}

export function typeLabel(amenity: string): string {
  if (amenity === 'Collège') return 'Collège';
  if (amenity === 'Lycée') return 'Lycée';
  if (amenity === 'kindergarten') return 'Crèche / Maternelle';
  return 'École';
}
