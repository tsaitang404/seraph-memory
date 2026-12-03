"""Explicit host configuration; never Agent-controlled retrieval arguments."""


def add_arguments(parser):
    parser.add_argument('--enable-prepared-bodies',action='store_true',
        help='Opt in to certified L2 body hints with canonical fallback; requires read connections, starts no maintenance.')
    parser.add_argument('--enable-l2-source-refresh',action='store_true',
        help='Opt in to bounded L2 source refresh on native readers; requires read connections and excludes lexical candidates. Capacity remains unverified.')


def options(parser,args):
    if (args.enable_prepared_bodies or args.enable_l2_source_refresh) and not args.read_connections:
        parser.error('Derived L2 reads require --read-connections 1..10.')
    if args.enable_l2_source_refresh and args.enable_lexical_index:
        parser.error('--enable-l2-source-refresh cannot be combined with --enable-lexical-index.')
    return dict(prepared_bodies=args.enable_prepared_bodies,l2_source_refresh=args.enable_l2_source_refresh)
