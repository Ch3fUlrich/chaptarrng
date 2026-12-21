export function versionLabel(version, medium) {
  const language = (version.language || '').toUpperCase();
  return language ? `${medium} ${language}` : medium;
}

export function versionState(version) {
  if (version.hasFiles) {
    return 'have';
  }

  return version.monitored ? 'wanted' : 'none';
}
