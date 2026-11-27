"""python -m rbdetect <command>. The .bat files in tournament/detector/ run these for you."""
import argparse
import sys


def main(argv=None):
    p = argparse.ArgumentParser(prog='rbdetect', description='Card detector for the Riftbound tournament overlay.')
    sub = p.add_subparsers(dest='command', required=True)

    refs = sub.add_parser('build-references', help='download every card and build the matching index (online)')
    refs.add_argument('--reindex', action='store_true', help='only rebuild index.npz from the images already here')
    refs.add_argument('--source', choices=['huggingface', 'riftcodex'],
                      help='where to get the card list (default: Hugging Face, then Riftcodex if that fails)')

    sub.add_parser('compare-sources', help="compare Riftcodex's card list with the downloaded one (online)")

    from . import capture, detect, replay, synth
    detect.add_arguments(sub.add_parser('run', help='watch the overhead camera and send played cards to the overlay'))
    replay.add_arguments(sub.add_parser('replay', help='run the board tracker over a recording'))
    capture.add_arguments(sub.add_parser('capture', help="record the overhead camera's frames for testing"))
    synth.add_arguments(sub.add_parser('synth', help='synthetic matching test on a folder of card images'))

    args = p.parse_args(argv)
    if args.command == 'build-references':
        from .cards import build_references
        build_references(reindex_only=args.reindex, source=args.source)
        return 0
    if args.command == 'compare-sources':
        from .cards import compare_sources
        compare_sources()
        return 0
    if args.command == 'run':
        return detect.run(args)
    if args.command == 'replay':
        return replay.run(args)
    if args.command == 'capture':
        return capture.run(args)
    if args.command == 'synth':
        return synth.run(args)


if __name__ == '__main__':
    sys.exit(main())
