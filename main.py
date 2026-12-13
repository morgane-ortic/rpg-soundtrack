import json
import os
import threading
import traceback
import vlc
from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
from pathlib import Path
from tkinter import Tk, filedialog, messagebox
from utils import format_duration

APP_DIR = Path(__file__).resolve().parent

# Audio file types accepted by the file dialog and by drag and drop
AUDIO_EXTS = ('.mp3', '.wav', '.flac', '.ogg', '.m4a', '.aac', '.webm')

PLAYLIST_EXT = '.json'
PLAYLIST_VERSION = 1   # bump if the playlist file format changes

# Kivy key codes
KEY_SPACE = 32
KEY_S = 115
KEY_DELETE = 127
KEY_UP = 273
KEY_DOWN = 274
KEY_RIGHT = 275
KEY_LEFT = 276


def is_audio(path):
    return path.lower().endswith(AUDIO_EXTS)


def audio_files_in(folder):
    '''All audio files in folder and its subfolders, in alphabetical order'''
    audio_files = []
    for current, subfolders, files in os.walk(folder):
        subfolders.sort()  # walk subfolders in alphabetical order
        audio_files += [os.path.join(current, f) for f in sorted(files) if is_audio(f)]
    return audio_files


class AudioPlayer(BoxLayout):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        # Tracks shown in the tracklist
        self.tracks = []

        self.player = vlc.MediaPlayer()  # Regular media player

        self.selected_index = 0     # currently highlighted track
        self.playing_index = None   # currently playing track

        em = self.player.event_manager()
        em.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_track_end)

        self.paused = False
        self.last_file_path = ''

        # Set up keyboard listener
        self.key_actions = {
            KEY_SPACE: self.toggle_pause,
            KEY_S: self.stop_audio,
            KEY_DELETE: self.remove_media,
            KEY_UP: self.move_track_up,
            KEY_DOWN: self.move_track_down,
            KEY_RIGHT: self.next_track,
            KEY_LEFT: self.previous_track,
        }
        Window.bind(on_key_down=self.on_key_down)

        # Accept files and folders dropped on the window
        self._dropped = None   # paths collected during a drag and drop
        Window.bind(on_drop_begin=self.on_drop_begin,
                    on_drop_file=self.on_file_drop,
                    on_drop_end=self.on_drop_end)


    ### OPENING FILES ###

    def open_dialog(self):
        '''Open dialog: audio files are added, a playlist replaces the list'''
        exts = AUDIO_EXTS + (PLAYLIST_EXT,)
        file_paths = tk_dialog(
            filedialog.askopenfilenames,
            title='Open audio files or a playlist',
            initialdir=self.last_file_path,
            filetypes=[
                ('Audio files and playlists', ' '.join('*' + ext for ext in exts)),
                ('All files', '*.*')
            ]
        )
        if file_paths:
            self.open_paths(file_paths)

    def open_paths(self, paths):
        '''Open files and folders, from the Open dialog or drag and drop.
        Playlists come first: the first one replaces the list, others are appended.
        Then audio files (and audio inside folders) are appended.
        Unsupported files are silently ignored.'''
        playlists = []
        audio_files = []
        for path in paths:
            if path.lower().endswith(PLAYLIST_EXT):
                playlists.append(path)
            elif os.path.isdir(path):
                audio_files += audio_files_in(path)
            elif is_audio(path):
                audio_files.append(path)

        for i, playlist_path in enumerate(playlists):
            self.load_playlist_file(playlist_path, replace=(i == 0))

        if audio_files:
            for audio_file in audio_files:
                self.add_media(audio_file)
            self.show_tracklist()

        if playlists or audio_files:
            last = paths[-1]
            self.last_file_path = last if os.path.isdir(last) else os.path.dirname(last)


    ### DRAG AND DROP ###
    # Items dropped together arrive one by one between drop_begin and drop_end:
    # collect them, then open them as one batch (like a multi-selection in Open).

    def on_drop_begin(self, window, *args):
        self._dropped = []

    def on_file_drop(self, window, file_path, x, y, *args):
        path = os.fsdecode(file_path)  # Kivy passes the path as bytes
        if self._dropped is None:  # no drop_begin received: open right away
            self.open_paths([path])
        else:
            self._dropped.append(path)

    def on_drop_end(self, window, *args):
        dropped, self._dropped = self._dropped, None
        if dropped:
            self.open_paths(dropped)


    ### PLAYLISTS ###

    def save_playlist(self, instance=None):
        '''Save the tracklist to a JSON playlist, paths relative to the playlist file'''
        if not self.tracks:
            return

        playlist_path = tk_dialog(
            filedialog.asksaveasfilename,
            title='Save playlist',
            initialdir=self.last_file_path,
            defaultextension=PLAYLIST_EXT,
            filetypes=[('Playlists', '*' + PLAYLIST_EXT)],
        )
        if not playlist_path:
            return

        base = os.path.dirname(playlist_path)
        tracks = []
        for track in self.tracks:
            try:
                path = os.path.relpath(track['file_path'], base)
            except ValueError:  # Windows: different drive, keep the absolute path
                path = track['file_path']
            tracks.append({'path': path, 'repeat': track['repeat']})

        with open(playlist_path, 'w', encoding='utf-8') as f:
            json.dump({'version': PLAYLIST_VERSION, 'tracks': tracks}, f, indent=2, ensure_ascii=False)
        self.last_file_path = base

    def load_playlist_file(self, playlist_path, replace=True):
        '''Load a JSON playlist: replace the tracklist (or append with replace=False).
        Missing files are skipped and listed in a short note.'''
        try:
            with open(playlist_path, encoding='utf-8') as f:
                data = json.load(f)
            tracks = data['tracks']
        except (OSError, ValueError, KeyError, TypeError) as e:
            tk_dialog(messagebox.showwarning, title='Load playlist',
                      message=f'Could not read playlist:\n{playlist_path}\n\n{e}')
            return

        if replace:
            self.stop_audio()
            self.tracks = []
            self.selected_index = 0

        base = os.path.dirname(os.path.abspath(playlist_path))
        missing = []
        for track in tracks:
            # Relative paths are relative to the playlist file (absolute ones stay as is)
            path = os.path.normpath(os.path.join(base, track['path']))
            if os.path.isfile(path):
                self.add_media(path, repeat=bool(track.get('repeat', False)))
            else:
                missing.append(track['path'])

        self.last_file_path = base
        self.show_tracklist()

        if missing:
            shown = '\n'.join(missing[:10]) + ('\n...' if len(missing) > 10 else '')
            tk_dialog(messagebox.showwarning, title='Load playlist',
                      message=f'{len(missing)} file(s) not found, skipped:\n\n{shown}')


    ### TRACKLIST EDITING ###

    def add_media(self, file_path, repeat=False):
        '''Adds a media file to the list (call show_tracklist() afterwards)'''
        media = vlc.Media(file_path)
        media.parse()  # reads the metadata, including the duration
        self.tracks.append({
            'file_path': file_path,
            'file_name': os.path.basename(file_path),
            'duration': media.get_duration(),  # in milliseconds
            'repeat': repeat,
        })

    def remove_media(self, instance=None):
        if not self.tracks:
            return

        removed_index = self.selected_index
        self.tracks.pop(removed_index)

        # Fix current selection
        if self.selected_index >= len(self.tracks):
            self.selected_index = max(0, len(self.tracks) - 1)

        # Keep playing_index pointing at the track that is actually playing
        if removed_index == self.playing_index:
            self.stop_audio()
        elif self.playing_index is not None and removed_index < self.playing_index:
            self.playing_index -= 1
        self.show_tracklist()

    def move_track_up(self, instance=None):
        self.move_track(-1)

    def move_track_down(self, instance=None):
        self.move_track(+1)

    def move_track(self, offset):
        '''Move the selected track by offset rows (-1 = up, +1 = down)'''
        i = self.selected_index
        j = i + offset
        if not 0 <= j < len(self.tracks):
            return

        self.tracks[i], self.tracks[j] = self.tracks[j], self.tracks[i]
        self._follow_swap(i, j)
        self.selected_index = j
        self.show_tracklist()

    def _follow_swap(self, a, b):
        '''Keep playing_index on the same track when tracks a and b swap places'''
        if self.playing_index == a:
            self.playing_index = b
        elif self.playing_index == b:
            self.playing_index = a


    ### PLAYBACK ###

    def play_audio(self, instance=None, index=None, select=True):
        '''Play the track at index (default: the selected track).
        select=False plays it without moving the selection.'''
        count = len(self.tracks)
        if count == 0:
            return

        target = self.selected_index if index is None else index
        target = max(0, min(target, count - 1))

        if select:
            self.selected_index = target

        # Resume only if the paused track is the one we're asked to play
        if self.paused and index is None and target == self.playing_index:
            self.resume_audio()
            return

        # Otherwise play the target track from the start
        self.player.set_media(vlc.Media(self.tracks[target]['file_path']))
        self.player.play()
        self.playing_index = target
        self.paused = False
        self.update_track_highlight()

    def stop_audio(self, instance=None):
        self.paused = False
        self.player.stop()
        self.playing_index = None
        self.update_track_highlight()

    def pause_audio(self, instance=None):
        if self.playing_index is None:  # nothing playing, nothing to pause
            return
        self.paused = True
        self.player.set_pause(1)  # explicit pause (player.pause() would toggle)

    def resume_audio(self):
        self.paused = False
        self.player.set_pause(0)

    def toggle_pause(self, instance=None):
        '''Pause or resume, only if a track is playing or paused'''
        if self.playing_index is None:
            return
        if self.paused:
            self.resume_audio()
        else:
            self.pause_audio()

    def next_track(self, instance=None):
        self._step_track(+1)

    def previous_track(self, instance=None):
        self._step_track(-1)

    def _step_track(self, offset):
        '''Play the track offset rows away from the playing track
        (or from the selection when nothing plays). Stops at the list ends.'''
        base = self.playing_index if self.playing_index is not None else self.selected_index
        target = base + offset
        if 0 <= target < len(self.tracks):
            self.play_audio(index=target)

    def _on_track_end(self, event):
        '''VLC event callback when a track finishes naturally'''

        # schedule to main thread if called from VLC thread
        if threading.current_thread() is not threading.main_thread():
            Clock.schedule_once(lambda dt: self._on_track_end(event))
            return

        count = len(self.tracks)
        ended = self.playing_index
        if count == 0 or ended is None or ended >= count:
            return

        # Repeat the track that just ended, or go to the next one (wraps around)
        next_index = ended if self.tracks[ended]['repeat'] else (ended + 1) % count
        # Selection follows playback only if it was on the track that just ended
        self.play_audio(index=next_index, select=(self.selected_index == ended))


    ### TRACKLIST DISPLAY ###

    def show_tracklist(self):
        '''Rebuild the tracklist rows from self.tracks'''
        self.ids.tracklist.data = [
            {
                'text': track['file_name'],
                'duration': format_duration(track['duration']),
                'index': i,
                **self._row_state(i),
            } for i, track in enumerate(self.tracks)]

    def _row_state(self, i):
        '''Display state of row i (the kv file picks colours and font weight from it)'''
        return {
            'selected': i == self.selected_index,
            'playing': i == self.playing_index,
            'checked': self.tracks[i]['repeat'],
        }

    def update_track_highlight(self):
        '''Refresh the row states without rebuilding the rows'''
        rv = self.ids.tracklist
        # rv.data can briefly be out of sync with the tracks (e.g. mid-removal)
        for i, row in enumerate(rv.data[:len(self.tracks)]):
            row.update(self._row_state(i))
        rv.refresh_from_data()

    def on_row_checkbox(self, index, active):
        self.tracks[index]['repeat'] = active

    def row_pressed(self, index, touch):
        '''Behaviour when a row is (double-)clicked'''
        self.selected_index = index
        self.update_track_highlight()

        if touch.is_double_tap:
            self.play_audio(index=index)


    ### KEYBOARD COMMANDS ###

    def on_key_down(self, window, key, *args):
        action = self.key_actions.get(key)
        if action is None:
            return False
        action()
        return True


class RPGSoundtrackApp(App):
    def build(self):
        self.title = 'RPG Soundtrack'
        # Register regular + bold files under one name so `bold: True` works
        LabelBase.register(
            name='NotoSans',
            fn_regular=str(APP_DIR / 'NotoSans-Medium.ttf'),
            fn_bold=str(APP_DIR / 'NotoSans-Bold.ttf'),
        )
        Builder.load_file(str(APP_DIR / 'audio_player.kv'))
        return AudioPlayer()


def tk_dialog(dialog, **kwargs):
    '''Run a Tk dialog (file picker, message box) without showing a Tk window'''
    root = Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        return dialog(parent=root, **kwargs)
    finally:
        root.destroy()


def main():
    try:
        RPGSoundtrackApp().run()
    except Exception:
        error_text = traceback.format_exc()
        print(error_text)
        tk_dialog(messagebox.showerror, title='RPG Soundtrack - Fatal Error', message=error_text)


if __name__ == '__main__':
    main()
