"""Entry point of the Windows .exe: settings window by default, the pet with --pet."""
import sys

if "--pet" in sys.argv[1:]:
    import deskboy
    deskboy.main()
else:
    import studio
    studio.main()
