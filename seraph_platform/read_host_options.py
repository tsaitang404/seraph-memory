"""Explicit host configuration; never Agent-controlled retrieval arguments."""


def add_arguments(parser):
    parser.add_argument('--record-query-observations',action='store_true',
        help='Record metadata for successful first-page lexical, semantic and hybrid tool searches; no query text. Off by default; unassigned instance, separate from workbench samples.')
    parser.add_argument('--record-operational-observations', action='store_true',
        help='Record authenticated native MCP outcomes and elapsed time without request or response content. Off by default.')
    parser.add_argument('--enable-native-numeric',action='store_true',
        help='Explicitly use the packaged native numeric kernel; fails if unavailable. Does not enable numeric caching or change knowledge gates. Capacity remains unverified.')
    parser.add_argument('--enable-staged-semantic-reads',action='store_true',
        help='Experimental model preparation outside transactions followed by native read-only snapshots; requires read connections. Capacity remains unverified.')
    parser.add_argument('--enable-prepared-bodies',action='store_true',
        help='Opt in to certified L2 body hints with canonical fallback; requires read connections, starts no maintenance.')
    parser.add_argument('--enable-l2-source-refresh',action='store_true',
        help='Opt in to bounded L2 source refresh on native readers; requires read connections and excludes lexical candidates. Capacity remains unverified.')


def options(parser,args):
    if getattr(args,'record_query_observations',False) and getattr(args,'action','serve')!='serve':
        parser.error('Query recording applies only to serve.')
    if getattr(args, 'record_operational_observations', False) and getattr(args, 'action', 'serve') != 'serve':
        parser.error('Operational recording applies only to serve.')
    if args.enable_staged_semantic_reads and not args.read_connections:
        parser.error('Staged semantic reads require --read-connections 1..10.')
    if (args.enable_prepared_bodies or args.enable_l2_source_refresh) and not args.read_connections:
        parser.error('Derived L2 reads require --read-connections 1..10.')
    if args.enable_l2_source_refresh and args.enable_lexical_index:
        parser.error('--enable-l2-source-refresh cannot be combined with --enable-lexical-index.')
    kernel=None
    if args.enable_native_numeric:
        if getattr(args,'action','serve')!='serve':
            parser.error('Native numeric settings apply only to serve.')
        from .numeric_kernel import NativeNumericKernel
        try:kernel=NativeNumericKernel()
        except ValueError as exc:parser.error(str(exc))
    return dict(record_operational_observations=getattr(args, 'record_operational_observations', False),
                record_query_observations=getattr(args,'record_query_observations',False),prepared_bodies=args.enable_prepared_bodies,l2_source_refresh=args.enable_l2_source_refresh,
                staged_semantic_reads=args.enable_staged_semantic_reads,vector_numeric_kernel=kernel)
