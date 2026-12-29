/**
 * Where this project's graph is. The SPA is one build for every project, so the shell writes the
 * store into the page it serves (src/main/web.js, `<meta name="graph-store">`) for a project whose
 * graph is in a Neo4j the user runs. No tag: Ontological DB, this package's own.
 */
export const IS_NEO4J = document.querySelector('meta[name="graph-store"]')?.content === 'neo4j'

/** The store's name as the screens say it. */
export const GRAPH_STORE_NAME = IS_NEO4J ? 'Neo4j' : 'Ontological'
