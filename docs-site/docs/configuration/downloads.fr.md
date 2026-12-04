# Téléchargements { #downloads }

![Réglages de téléchargement](../assets/images/settings/downloads.webp){ width="400" }

Utilisez cette section pour contrôler les préférences de téléchargement yt-dlp, le routage proxy, la recherche simultanée et les fournisseurs de paroles. Ces paramètres peuvent également être configurés avec [Variables de l'environnement](environments.md) lorsqu'un déploiement a besoin de valeurs fixes.

### codec vidéo yt-dlp { #yt-dlp-video-codec }

Une préférence de codec vidéo facultative pour yt-dlp. Laissez ce champ vide pour utiliser la sélection par défaut de yt-dlp.

Les navigateurs des appareils Apple ont une prise en charge limitée des codecs, définissez-la sur `avc` en cas de problèmes de lecture vidéo.

### résolution vidéo yt-dlp { #yt-dlp-video-resolution }

La résolution vidéo maximale préférée. Choisissez `Default` pour conserver le comportement actuel, ou sélectionnez `360p`, `480p`, `720p`, `1080p` ou `2160p` pour limiter les téléchargements vidéo à cette résolution ou en dessous.

### uRL du proxy yt-dlp { #yt-dlp-proxy-url }

Une URL proxy facultative pour yt-dlp et les demandes sortantes associées. Les URL proxy HTTP, HTTPS, SOCKS4 et SOCKS5 sont prises en charge. Laissez ce champ vide pour vous connecter directement.

### version yt-dlp { #yt-dlp-version }

Utilisez **Vérifier la version** pour afficher la version yt-dlp installée. **Mettre à jour yt-dlp** installe la version stable, tandis que **Installer yt-dlp Nightly** installe la version nightly. Mettez à jour yt-dlp lorsqu'un fournisseur change ou lorsque la version actuelle ne fonctionne plus avec une source vidéo.

Dans Docker, définissez `YTDLP_PATH=/data/tools/yt-dlp` et conservez `/data` sur un stockage persistant afin que les mises à jour survivent au remplacement du conteneur. Consultez les [variables d'environnement](environments.md#downloads-and-external-tools) pour en savoir plus.

### Recherche YouTube parallèle { #parallel-youtube-search }

Recherchez la requête d'origine et une variante de karaoké en même temps. Cela peut donner des résultats plus utiles, mais cela crée des demandes sortantes supplémentaires.

### Fournisseurs de paroles { #lyrics-providers }

La liste affiche tous les fournisseurs de paroles intégrés (Musixmatch, NetEase et LRCLIB) ainsi que les [fournisseurs personnalisés](custom-lyrics-provider.md) que vous avez installés.

- **Fournisseur par défaut**. Choisissez-le dans la liste déroulante. L’application l’interroge en premier et utilise directement les paroles qu’il trouve. Par défaut, il s’agit de Musixmatch, qui nécessite `MUSIXMATCH_TOKEN`.
- **Fournisseurs de secours**. Si le fournisseur par défaut ne trouve rien, l’application interroge les fournisseurs cochés de haut en bas, par groupes de trois. Dès qu’un groupe trouve de bonnes paroles synchronisées, l’application ignore les groupes suivants. Utilisez les flèches pour placer les fournisseurs auxquels vous faites le plus confiance en haut de la liste. Décochez un fournisseur s’il est indisponible ou si vous souhaitez l’ignorer.

Lorsqu’un fournisseur est trop lent ou échoue, l’application le met en pause pendant 30 secondes. En cas d’échecs répétés, cette durée augmente jusqu’à 5 minutes. La mention **En pause** indique le temps restant. La mention **Jeton requis** indique que le fournisseur doit être configuré avant de pouvoir être interrogé.
