"""Tk panel for both routing generations; public targets remain read-only."""
from pathlib import Path
from queue import Queue, Empty
from threading import Thread
import json
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from . import github_federation as fed


class FederationPanel(tk.Toplevel):
    def __init__(self, owner, locals_root):
        super().__init__(owner)
        self.title('Kristal Manager — Fédération GitHub')
        self.geometry('1140x750')
        self.minsize(800, 550)
        self.locals_root = Path(locals_root)
        self.registry = tk.StringVar(value=str(fed.default_registry()))
        self.clones = tk.StringVar(value=str(fed.default_clones()))
        self.status = tk.StringVar(value='Registre local : aucune autorité de publication.')
        self.q = Queue()
        self.busy = False
        self.pending_copy = None
        self.buttons = []
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.layout()
        self.after(150, self.poll)
        if Path(self.registry.get()).is_file():
            self.observe(False)

    def layout(self):
        page = ttk.Frame(self, padding=12)
        page.pack(fill='both', expand=True)
        ttk.Label(page, text='Fédération GitHub · registre v1 ou v2',
                  font=('Segoe UI', 16, 'bold')).pack(anchor='w')
        for label, var in [('Registre local', self.registry), ('Racine des clones', self.clones)]:
            row = ttk.Frame(page); row.pack(fill='x', pady=3)
            ttk.Label(row, text=label, width=19).pack(side='left')
            ttk.Entry(row, textvariable=var).pack(side='left', fill='x', expand=True)
        bar = ttk.Frame(page); bar.pack(fill='x', pady=8)
        for label, fn in [('Initialiser / cloner', self.initialize),
                          ('Actualiser localement', lambda: self.observe(False)),
                          ('Vérifier GitHub', lambda: self.observe(True)),
                          ('Préparer les candidats', self.prepare),
                          ('Prévisualiser copie locale', self.preview_copy),
                          ('Appliquer copie locale', self.apply_copy)]:
            b = ttk.Button(bar, text=label, command=fn)
            b.pack(side='left', padx=(0, 5)); self.buttons.append(b)
        ttk.Label(page, textvariable=self.status, wraplength=1080).pack(anchor='w', pady=5)
        area = ttk.Frame(page); area.pack(fill='both', expand=True)
        columns = ('repo','members','visibility','state','dirty','bootstrap','remote')
        self.table = ttk.Treeview(area, columns=columns, show='headings', selectmode='extended')
        for key, label, width in zip(columns, ['Dépôt','Kristals','Visibilité registre','État Git','Modifié','Bootstrap fichiers','GitHub'],
                                      [210, 180, 130, 160, 75, 120, 130]):
            self.table.heading(key, text=label)
            self.table.column(key, width=width, stretch=key in ('repo','members'))
        y = ttk.Scrollbar(area, orient='vertical', command=self.table.yview)
        x = ttk.Scrollbar(area, orient='horizontal', command=self.table.xview)
        self.table.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        self.table.grid(row=0, column=0, sticky='nsew')
        y.grid(row=0, column=1, sticky='ns'); x.grid(row=1, column=0, sticky='ew')
        area.rowconfigure(0, weight=1); area.columnconfigure(0, weight=1)
        self.detail = tk.Text(page, height=7, wrap='word', state='disabled')
        self.detail.pack(fill='x', pady=6)
        self.table.bind('<<TreeviewSelect>>', self.details)
        ttk.Label(page, text='Sélectionner des dépôts privés pour préparer leurs membres. Dépôts publics : observation uniquement. Bootstrap et prévisualisation requis. Aucun push.', wraplength=1090).pack(anchor='w')
        self.rows = {}

    def paths(self):
        return Path(self.clones.get()), Path(self.registry.get())

    def begin(self, fn, label):
        if self.busy:
            return
        self.busy = True
        self.status.set(label)
        for b in self.buttons:
            b.configure(state='disabled')
        def worker():
            try:
                self.q.put(('ok', fn()))
            except Exception as exc:
                self.q.put(('error', str(exc)))
        Thread(target=worker, daemon=True).start()

    def progress(self, value):
        self.q.put(('progress', value))

    def poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == 'progress':
                    self.status.set(data); continue
                self.busy = False
                for b in self.buttons:
                    b.configure(state='normal')
                if kind == 'error':
                    self.status.set('Opération arrêtée : ' + data[:350])
                    messagebox.showerror('Opération arrêtée', data, parent=self)
                elif 'repositories' in data and isinstance(data['repositories'], list):
                    self.rows = {r['repository']: r for r in data['repositories']}
                    self.table.delete(*self.table.get_children())
                    for name, r in self.rows.items():
                        self.table.insert('', 'end', iid=name, values=(name, ', '.join(r['members']),r['registered_visibility'],
                            r['status'], str(r.get('dirty','?')), str(r.get('bootstrap_files_present','?')),
                            r['remote_visibility']))
                    self.status.set(f"{len(self.rows)} dépôts observés ; {data['blocked']} bloqués. Qualification non évaluée.")
                else:
                    if data.get('status') == 'DRY_RUN':
                        self.pending_copy = (self.preview_request, data)
                    self.status.set(data.get('status','Terminé'))
                    self.show(data)
                    if data.get('status') == 'REGISTRY_CREATED':
                        self.observe(False)
        except Empty:
            pass
        self.after(150, self.poll)

    def show(self, data):
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('end', json.dumps(data, ensure_ascii=False, indent=2, default=str))
        self.detail.configure(state='disabled')

    def details(self, _event=None):
        self.show([self.rows[x] for x in self.table.selection() if x in self.rows])

    def initialize(self):
        c, r = self.paths()
        if r.exists():
            messagebox.showinfo('Registre existant', 'Aucun remplacement automatique. Utiliser Actualiser.', parent=self)
            return
        if not messagebox.askyesno('Initialisation', 'Initialisation historique v1 : vérifier les 45 dépôts privés et cloner les absents ? La migration v2 se fait avec le pack séparé. Aucun push.', parent=self):
            return
        self.begin(lambda: fed.bootstrap(c, r, clone=True, progress=self.progress), 'Initialisation…')

    def observe(self, remote):
        c, r = self.paths()
        if remote and not messagebox.askyesno('Contrôle distant', 'Lire les métadonnées GitHub des dépôts du registre chargé ? Aucun changement distant.', parent=self):
            return
        self.begin(lambda: fed.audit(c, r, remote=remote, progress=self.progress), 'Observation…')

    def prepare(self):
        selected = self.table.selection()
        if not selected:
            messagebox.showinfo('Sélection', 'Sélectionner un ou plusieurs dépôts.', parent=self); return
        slugs = [s for n in selected for s in self.rows[n]['members']]
        raw = simpledialog.askstring('Kristals', 'Slugs séparés par des virgules (modifier pour choisir une partie) :',
                                     initialvalue=', '.join(slugs), parent=self)
        if not raw: return
        slugs = [s.strip() for s in raw.split(',') if s.strip()]
        allowed = {s for n in selected for s in self.rows[n]['members']}
        if not set(slugs) <= allowed:
            messagebox.showerror('Sélection', 'Un slug est hors des dépôts sélectionnés.', parent=self); return
        kit = filedialog.askopenfilename(title='Choisir le tools/kristal.py du Kit de confiance', parent=self)
        if not kit: return
        parent = filedialog.askdirectory(title='Dossier privé pour les candidats', parent=self)
        if not parent: return
        from datetime import datetime
        out = Path(parent) / ('federation-candidates-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        _, r = self.paths()
        self.begin(lambda: fed.stage(r, self.locals_root, Path(kit), out, slugs, write=True), 'Préparation privée…')

    def preview_copy(self):
        self.pending_copy = None
        selected = self.table.selection()
        if len(selected) != 1:
            messagebox.showinfo('Sélection', 'Choisir un seul dépôt.', parent=self); return
        name = selected[0]
        candidate = filedialog.askdirectory(title='Dossier du candidat pour ' + name, parent=self)
        if not candidate: return
        raw = simpledialog.askstring('Kristals', 'Slugs exacts du candidat, séparés par des virgules :',
                                     initialvalue=', '.join(self.rows[name]['members']), parent=self)
        if not raw: return
        slugs = [s.strip() for s in raw.split(',') if s.strip()]
        c, r = self.paths()
        self.preview_request = (c, r, Path(candidate), name, slugs)
        def plan():
            result = fed.local_sync(r, c, Path(candidate), name, slugs)
            result['command_hint'] = 'CLI github-federation sync-local --apply --plan-token ' + result['plan_token']
            return result
        self.begin(plan, 'Prévisualisation sans écriture…')

    def apply_copy(self):
        if not self.pending_copy:
            messagebox.showinfo('Prévisualisation', 'Prévisualiser une copie valide avant de l’appliquer.', parent=self); return
        (c, r, candidate, name, slugs), plan = self.pending_copy
        if self.paths() != (c, r) or self.table.selection() != (name,):
            messagebox.showerror('Prévisualisation', 'Le contexte a changé ; relancer la prévisualisation.', parent=self); return
        retire = plan['retire_count']
        prompt = ('Appliquer la copie locale pour ' + name + ' ? Aucun commit ni push. '
                  'Une sauvegarde et un reçu de restauration seront créés.')
        if retire:
            prompt += f'\n{retire} fichier(s) obsolète(s) seront retirés des seuls membres sélectionnés. Consulter le plan détaillé.'
        if not messagebox.askyesno('Confirmer la copie locale', prompt, parent=self):
            return
        self.pending_copy = None
        self.begin(lambda: fed.local_sync(r, c, candidate, name, slugs, token=plan['plan_token'],
                                           apply=True, allow_retire=bool(retire)), 'Copie locale vérifiée…')

    def close(self):
        if self.busy:
            messagebox.showinfo('Opération en cours', 'Attendre la fin du lot. En cas de refus distant, il s’arrêtera automatiquement.', parent=self)
            return
        self.destroy()
