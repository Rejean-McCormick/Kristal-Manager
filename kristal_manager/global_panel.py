"""Fenêtre intégrée du pipeline global, explicable, en lecture seule des Kristals."""
from __future__ import annotations

from pathlib import Path
import json
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser


class GlobalAnalysisPanel(tk.Toplevel):
    def __init__(self, manager):
        super().__init__(manager)
        self.manager = manager
        self.title('Centre d’analyse globale — Kristal Manager')
        self.geometry('1180x755')
        self.minsize(850, 560)
        self.transient(manager)
        self.result = None
        self.entries = []
        self.update_catalogue = tk.BooleanVar(value=True)
        self.verify_locally = tk.BooleanVar(value=False)
        self.problems_only = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value='Prêt. Aucune modification des Kristals.')
        self._layout()
        self._restore_last_report()
        self.protocol('WM_DELETE_WINDOW', self._close)

    def _layout(self):
        top = ttk.Frame(self, padding=15)
        top.pack(fill='both', expand=True)
        ttk.Label(top, text='Analyse globale · Arketype + mots-clés + UNESCO + diK',
                  style='H2.TLabel').pack(anchor='w')
        ttk.Label(top, text='Source : dossier affiché dans la fenêtre principale. Propositions seulement, jamais une qualification C1/C2/C3.',
                  wraplength=1100, style='Sub.TLabel').pack(anchor='w', pady=(3, 9))
        options = ttk.Frame(top)
        options.pack(fill='x', pady=(2, 5))
        ttk.Checkbutton(options, text='Actualiser le catalogue (cache incrémental)',
                        variable=self.update_catalogue).pack(side='left')
        ttk.Checkbutton(options, text='Vérifier aussi les fichiers enregistrés (plus lent)',
                        variable=self.verify_locally).pack(side='left', padx=(16, 0))
        self.start = ttk.Button(options, text='Scanner et analyser les Kristals',
                                style='Primary.TButton', command=self._run)
        self.start.pack(side='right')
        self.progress = ttk.Progressbar(top, mode='indeterminate')
        self.progress.pack(fill='x', pady=(7, 5))
        ttk.Label(top, textvariable=self.status, style='Sub.TLabel', wraplength=1100).pack(anchor='w', pady=(1, 8))
        filterline = ttk.Frame(top)
        filterline.pack(fill='x', pady=(1, 5))
        ttk.Checkbutton(filterline, text='Afficher seulement les problèmes techniques',
                        variable=self.problems_only, command=self._fill).pack(side='left')
        ttk.Label(filterline, text='Double-cliquer sur un Kristal pour voir les preuves et les propositions.',
                  style='Sub.TLabel').pack(side='right')
        main = ttk.Frame(top)
        main.pack(fill='both', expand=True)
        columns = ('title','priority','readiness','content_status','proposed_arketype','proposed_unesco_domain','proposed_unesco','keywords')
        self.table = ttk.Treeview(main, columns=columns, show='headings', height=16)
        for key, label, width in [
            ('title','Kristal',210), ('priority','Priorité',85), ('readiness','Structure',135),
            ('content_status','Contenu',140), ('proposed_arketype','ARK suggéré',100),
            ('proposed_unesco_domain','Domaine UNESCO',100),
            ('proposed_unesco','Micro UNESCO',110), ('keywords','Mots-clés observés',360)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=75, stretch=key in ('title','keywords'))
        sy = ttk.Scrollbar(main, orient='vertical', command=self.table.yview)
        sx = ttk.Scrollbar(main, orient='horizontal', command=self.table.xview)
        self.table.grid(row=0,column=0,sticky='nsew')
        sy.grid(row=0,column=1,sticky='ns')
        sx.grid(row=1,column=0,sticky='ew')
        main.rowconfigure(0,weight=1);main.columnconfigure(0,weight=1)
        self.table.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.table.tag_configure('blocker', foreground='#9c3428')
        self.table.tag_configure('warning', foreground='#9e631c')
        self.table.bind('<Double-1>', lambda _evt: self._details())
        buttons = ttk.Frame(top)
        buttons.pack(fill='x', pady=(10, 0))
        self.open_html_button = ttk.Button(buttons, text='Ouvrir rapport HTML', command=self._open_html)
        self.open_html_button.pack(side='left')
        self.open_zip_button = ttk.Button(buttons, text='Voir ZIP des problèmes', command=self._open_zip_folder)
        self.open_zip_button.pack(side='left', padx=(7,0))
        self.plan_button = ttk.Button(buttons, text='Voir plan de corrections', command=self._open_plan)
        self.plan_button.pack(side='left', padx=(7,0))
        ttk.Button(buttons, text='Normaliser les noms en lot…',
                   command=self.manager.open_batch_rename).pack(side='left',padx=(7,0))
        ttk.Button(buttons,text='Fermer',command=self._close).pack(side='right')
        self._set_running(False)

    def _restore_last_report(self):
        # Read an existing report only if its source corresponds to the displayed root.
        try:
            from .global_analysis import RAPPORTS_PATH
            paths = sorted(RAPPORTS_PATH.glob('analyse-*/rapport_global.json'), reverse=True)
            source = str(Path(self.manager.path_var.get()).expanduser().resolve()).casefold()
            for path in paths[:20]:
                obj = json.loads(path.read_text('utf-8'))
                if obj.get('source','').casefold() == source:
                    self.result = {'report_directory': str(path.parent),
                                   'problem_archive': str(path.parent.parent / ('problemes-' + path.parent.name + '.zip')),
                                   'html_report': str(path.parent / 'semantique' / 'rapport.html'),
                                   'global_report': obj}
                    self.render_result(self.result, restored=True)
                    break
        except (OSError, ValueError, json.JSONDecodeError):
            pass

    def _set_running(self, running: bool):
        self.start.configure(state='disabled' if running else 'normal')
        if running:self.progress.start(15)
        else:self.progress.stop()
        available = bool(self.result)
        for button in (self.open_html_button,self.open_zip_button,self.plan_button):
            button.configure(state='normal' if available else 'disabled')

    def _run(self):
        if self.manager.busy:
            messagebox.showinfo('Opération en cours','Une autre opération est déjà en cours.',parent=self)
            return
        if self.manager.start_global_analysis(update_catalogue=self.update_catalogue.get(),
                                              verify_locally=self.verify_locally.get()):
            self.status.set('Analyse en cours… les fichiers sources restent inchangés.')
            self._set_running(True)

    def render_error(self, error: str):
        self._set_running(False)
        self.status.set('Analyse interrompue : ' + error)

    def render_result(self, result: dict, *, restored: bool=False):
        self.result = result
        self.entries = result['global_report']['entries']
        self._fill()
        c = result['global_report']['counts']
        self.status.set(f"{c['kristals']} Kristals · {c['blocker']} bloqueurs observés · "
                        f"{c['warning']} avertissements · {c['review']} à classifier/revoir"
                        + f" · {c.get('arketype_candidates',0)} ARK proposés · {c.get('unesco_micro_candidates',0)} UNESCO proposés"
                        + (' · dernier rapport conservé' if restored else ' · export ZIP créé'))
        self._set_running(False)

    def _fill(self):
        self.table.delete(*self.table.get_children())
        for i,r in enumerate(self.entries):
            if self.problems_only.get() and r['priority'] not in ('blocker','warning'):
                continue
            values=(r['title'],r['priority'],r['readiness'],r['content_status'],
                    r['proposed_arketype'] or '—', r['proposed_unesco_domain'] or '—',
                    r['proposed_unesco'] or '—',
                    ', '.join(r['keywords'][:6]))
            self.table.insert('','end',iid=str(i),values=values,tags=(r['priority'],))

    def _details(self):
        selected=self.table.selection()
        if not selected:return
        row=self.entries[int(selected[0])]
        popup=tk.Toplevel(self)
        popup.title('Observations et propositions — ' + row['title'])
        popup.geometry('900x620')
        frame=ttk.Frame(popup,padding=12);frame.pack(fill='both',expand=True)
        ttk.Label(frame,text=row['title']+' · données de triage non validées',style='H2.TLabel').pack(anchor='w')
        text=tk.Text(frame,wrap='word',font=('Consolas',10))
        text.pack(fill='both',expand=True,pady=(8,0))
        mapping = {}
        try:
            report_dir=Path(self.result['report_directory'])
            for x in json.loads((report_dir / 'correspondance_rapports.json').read_text('utf-8')):
                mapping[x['path']] = x.get('detail_file')
            path=mapping.get(row['path'])
            detail=json.loads((report_dir/path).read_text('utf-8')) if path else {}
            data={'synthese_globale':row, 'indices_detailles': detail}
        except (OSError, ValueError, json.JSONDecodeError, TypeError):
            data={'synthese_globale':row}
        text.insert('1.0',json.dumps(data,ensure_ascii=False,indent=2))
        text.configure(state='disabled')
        ttk.Button(frame,text='Fermer',command=popup.destroy).pack(anchor='e',pady=(7,0))

    def _open_html(self):
        if self.result:
            path=Path(self.result['html_report'])
            if path.is_file():webbrowser.open(path.resolve().as_uri())

    def _open_zip_folder(self):
        if self.result:
            path=Path(self.result['problem_archive'])
            if path.is_file():
                # Show exact ZIP location without uploading anything.
                messagebox.showinfo('ZIP des problèmes prêt',str(path),parent=self)
            else:
                messagebox.showwarning('Archive introuvable','Le ZIP doit être régénéré.',parent=self)

    def _open_plan(self):
        if self.result:
            path=Path(self.result['report_directory']) / 'plan_corrections.json'
            if path.is_file():
                popup=tk.Toplevel(self);popup.title('Plan des corrections (prévisualisation seulement)')
                popup.geometry('850x610')
                txt=tk.Text(popup,wrap='word',font=('Consolas',10))
                txt.pack(fill='both',expand=True)
                txt.insert('1.0',path.read_text('utf-8'))
                txt.configure(state='disabled')

    def _close(self):
        if getattr(self.manager,'_global_dialog',None) is self:
            self.manager._global_dialog = None
        self.destroy()
