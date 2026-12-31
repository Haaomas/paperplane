#!/usr/bin/env python3
"""Prépare une paire OS/menu pour revue, sans publier ni modifier les sources.

Depuis paperplane, avec paperplane-menu à côté, place chaque dépôt sur
la branche qui contient tes changements et valide-les avec git commit.
  python3 -I fork/sync.py
  python3 -I fork/sync.py --prepare ../candidate-01

Le premier appel liste les différences avec les deux main officiels.
Le second refait la comparaison puis fusionne chaque HEAD local sur la
base officielle dans deux clones indépendants. Vérifie les SHA dans
sources.json avant de construire. En cas de conflit, examine git status
dans le clone indiqué, corrige la branche source et relance vers un
nouveau dossier. Seul un dossier avec sources.json est complet.

Garde les changements permanents dans les branches sources. Configure
la version et la clé publique uniquement dans le candidat, selon
fork/README.md. Les URL et clés officielles restent en place jusque-là.
Choisis une version supérieure à la base ET à la dernière version publiée.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('paperplane', 'paperplane-menu')


def git(repo, *args):
    return subprocess.check_output(
        ['git', '-C', str(repo), *args], text=True, stderr=None
    ).strip()


def inspect_repo(repo, url):
    if Path(git(repo, 'rev-parse', '--show-toplevel')).resolve() != repo:
        raise ValueError(f'Dépôt attendu dans {repo}')
    if git(repo, 'status', '--porcelain'):
        raise ValueError(f'Changements non validés dans {repo}')
    local = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'fetch', '--no-tags', '--no-recurse-submodules', url, 'refs/heads/main')
    official = git(repo, 'rev-parse', 'FETCH_HEAD')
    base = git(repo, 'merge-base', official, local)
    print(f'\n{repo.name} | officiel {official} | fork {local}')
    for label, start, end in [('À intégrer', local, official), ('Fork', official, local)]:
        print(label, git(repo, 'log', '--oneline', f'{start}..{end}') or '—', sep='\n')
    return dict(official=official, fork=local, base=base, url=url)


def integrate(source, dest, pins):
    git(source, 'clone', '--no-hardlinks', '--no-checkout', str(source), str(dest))
    # FETCH_HEAD may be unreachable from any local branch.
    git(dest, 'fetch', '--no-tags', 'origin', pins['official'], pins['fork'])
    git(dest, 'remote', 'remove', 'origin')
    git(dest, 'switch', '-c', 'candidate', pins['official'])
    try:
        git(dest, '-c', 'rerere.enabled=false', 'merge', '--no-edit', '--no-ff',
            '-m', 'Apply fork changes on PaperPlaneOS main', pins['fork'])
    except subprocess.CalledProcessError:
        print(git(dest, 'status', '--short'), file=sys.stderr)
        raise
    for key in ('official', 'fork'):
        git(dest, 'merge-base', '--is-ancestor', pins[key], 'HEAD')
    pins['candidate'] = git(dest, 'rev-parse', 'HEAD')
    print(git(dest, 'diff', '--stat', pins['official'], 'HEAD') or 'Identique à la base')


def prepare(root, output, urls):
    pins = {name: inspect_repo(root / name, urls[name]) for name in NAMES}
    if output is None:
        return
    output = output.resolve()
    if any(output.is_relative_to(root / name) for name in NAMES):
        raise ValueError('Choisis un dossier hors des deux sources')
    output.mkdir()
    for name in NAMES:
        integrate(root / name, output / name, pins[name])
    os_repo = output / 'paperplane'
    subprocess.run([sys.executable, '-IB', '-m', 'unittest', 'discover',
                    '-s', 'fork'], cwd=os_repo, check=True)
    for name in NAMES:
        repo = output / name
        if git(repo, 'status', '--porcelain') or git(repo, 'rev-parse', 'HEAD') != pins[name]['candidate']:
            raise ValueError(f'Candidat modifié pendant les tests dans {repo}')
    tmp = output / 'sources.tmp'
    tmp.write_text(json.dumps(pins, indent=2) + '\n')
    tmp.rename(output / 'sources.json')
    print(f'Sources prêtes pour revue dans {output}. Aucune image publiée.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--prepare', type=Path, metavar='DOSSIER')
    args = parser.parse_args()
    try:
        prepare(ROOT.parent, args.prepare,
                {name: f'https://github.com/PaperPlaneOS/{name}.git' for name in NAMES})
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Préparation interrompue — {error}')
