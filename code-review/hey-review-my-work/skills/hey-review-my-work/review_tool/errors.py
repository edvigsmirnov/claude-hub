"""Errors that end a command with a message for its caller."""


class ReviewError(Exception):
    pass


class NoWorkFolderError(ReviewError):
    pass


class ReviewHeldError(ReviewError):
    """Another running Claude Code session holds the review; holder is its holder record."""

    def __init__(self, holder):
        super().__init__(f"held by session {holder.get('session') or '?'} (pid {holder['pid']})")
        self.holder = holder
