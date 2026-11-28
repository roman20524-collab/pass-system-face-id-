"""Простая админка: регистрация сотрудников и выдача бумажных кодов."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import requests
import config


class Admin(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Сотрудники и пропуска')
        self.geometry('900x600')
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.name = tk.StringVar()
        self.employee_code = tk.StringVar()
        self.access_mode = tk.StringVar(value='face')
        self.photo = ''
        self.key_file = ''
        self.status = tk.StringVar(value='Добавьте сотрудника и выберите способ пропуска')

        form = ttk.LabelFrame(self, text='Добавить сотрудника', padding=12)
        form.pack(fill='x', padx=12, pady=12)
        for label, variable in [('Имя', self.name), ('Табельный номер', self.employee_code)]:
            ttk.Label(form, text=label).pack(anchor='w')
            ttk.Entry(form, textvariable=variable, width=48).pack(anchor='w', pady=(2, 7))

        ttk.Label(form, text='Способ прохода').pack(anchor='w')
        methods = ttk.Frame(form)
        methods.pack(anchor='w', pady=4)
        ttk.Radiobutton(methods, text='По лицу', variable=self.access_mode, value='face').pack(side='left', padx=(0, 12))
        ttk.Radiobutton(methods, text='По пятизначному бумажному коду',
                        variable=self.access_mode, value='code').pack(side='left')
        ttk.Radiobutton(methods, text='По QR-коду (Telegram)',
                        variable=self.access_mode, value='qr').pack(side='left', padx=(12, 0))
        self.photo_label = ttk.Label(form, text='Фото не выбрано (требуется для пропуска по лицу)')
        self.photo_label.pack(anchor='w')
        self.key_label = ttk.Label(form, text='Ключ начальства не выбран')
        self.key_label.pack(anchor='w')

        actions = ttk.Frame(form)
        actions.pack(anchor='w', pady=8)
        self.form_buttons = []
        for label, command in [('Выбрать фото', self.choose_photo), ('Добавить сотрудника', self.add),
                               ('Выбрать ключ начальства', self.choose_key),
                               ('Создать новый ключ начальства', self.rotate_key)]:
            button = ttk.Button(actions, text=label, command=command)
            button.pack(side='left', padx=(0, 5))
            self.form_buttons.append(button)

        ttk.Label(self, textvariable=self.status, padding=8).pack(fill='x')
        toolbar = ttk.Frame(self)
        toolbar.pack(fill='x', padx=12)
        ttk.Button(toolbar, text='Обновить', command=self.refresh).pack(side='left', padx=(0, 5))
        ttk.Button(toolbar, text='Перевыпустить код', command=self.rotate_pass_code).pack(side='left', padx=5)
        ttk.Button(toolbar, text='Перевыпустить QR', command=self.rotate_qr).pack(side='left', padx=5)
        ttk.Button(toolbar, text='Удалить сотрудника', command=self.delete).pack(side='left', padx=5)

        tabs = ttk.Notebook(self)
        tabs.pack(expand=True, fill='both', padx=12, pady=10)
        self.people = ttk.Treeview(tabs, columns=('name', 'code', 'mode'), show='headings')
        for key, label, width in [('name', 'Имя', 260), ('code', 'Табельный номер', 220), ('mode', 'Способ прохода', 220)]:
            self.people.heading(key, text=label)
            self.people.column(key, width=width)
        tabs.add(self.people, text='Сотрудники')
        self.events = ttk.Treeview(tabs, columns=('time', 'name', 'status', 'reason'), show='headings')
        for key, label in [('time', 'Время'), ('name', 'Имя'), ('status', 'Результат'), ('reason', 'Причина')]:
            self.events.heading(key, text=label)
        tabs.add(self.events, text='Последние 200 проверок')
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()

    def request(self, method, path, **kwargs):
        response = requests.request(method, config.API_URL + path,
                                    headers={'X-API-Key': config.ADMIN_KEY}, timeout=35, **kwargs)
        try:
            data = response.json()
        except ValueError:
            raise ValueError(f'Некорректный ответ API: HTTP {response.status_code}')
        if not response.ok:
            raise ValueError(data.get('error', f'HTTP {response.status_code}'))
        return data

    def run(self, job, done):
        for button in self.form_buttons:
            button.state(['disabled'])
        self.status.set('Выполняется запрос...')
        future = self.pool.submit(job)

        def poll():
            if not future.done():
                self.after(100, poll)
                return
            for button in self.form_buttons:
                button.state(['!disabled'])
            try:
                result = future.result()
            except Exception as error:
                self.status.set('Ошибка запроса')
                messagebox.showerror('Ошибка', str(error))
                return
            self.status.set('Готово')
            done(result)
        self.after(100, poll)

    def choose_photo(self):
        self.photo = filedialog.askopenfilename(filetypes=[('Фотографии', '*.jpg *.jpeg *.png *.webp *.bmp')])
        self.photo_label.config(text=Path(self.photo).name if self.photo else 'Фото не выбрано')

    def choose_key(self):
        self.key_file = filedialog.askopenfilename(filetypes=[('Текстовый файл', '*.txt'), ('Все файлы', '*.*')])
        self.key_label.config(text=Path(self.key_file).name if self.key_file else 'Ключ начальства не выбран')

    def add(self):
        name = self.name.get().strip()
        employee_code = self.employee_code.get().strip()
        mode = self.access_mode.get()
        if not name or not employee_code:
            messagebox.showerror('Данные', 'Заполните имя и табельный номер')
            return
        if mode == 'face' and not self.photo:
            messagebox.showerror('Данные', 'Для пропуска по лицу выберите фотографию сотрудника')
            return
        photo_path, key_path = self.photo, self.key_file
        data = {'name': name, 'employee_code': employee_code, 'access_mode': mode}

        def job():
            with ExitStack() as stack:
                files = {}
                if mode == 'face':
                    files['photo'] = stack.enter_context(open(photo_path, 'rb'))
                if key_path:
                    files['supervisor_key_file'] = stack.enter_context(open(key_path, 'rb'))
                return self.request('POST', '/api/people', data=data, files=files or None)

        def done(result):
            code = result.get('paper_code')
            if code:
                self.save_paper_slip(result['name'], employee_code, code)
            elif result.get('qr_sent'):
                messagebox.showinfo('QR-пропуск', 'QR-код отправлен в настроенный Telegram-чат.')
            self.name.set('')
            self.employee_code.set('')
            self.photo = ''
            self.photo_label.config(text='Фото не выбрано (требуется для пропуска по лицу)')
            self.key_file = ''
            self.key_label.config(text='Ключ начальства не выбран')
            self.refresh()
        self.run(job, done)

    def save_paper_slip(self, name, employee_code, code):
        path = filedialog.asksaveasfilename(
            title='Сохранить бумажный пропуск для печати',
            initialfile=f'pass_{employee_code}.txt', defaultextension='.txt',
            filetypes=[('Текстовый файл', '*.txt')])
        if not path:
            messagebox.showinfo('Код создан', f'Запишите этот код на бумажный пропуск: {code}\n'
                                'Если потеряете его, выберите сотрудника и нажмите «Перевыпустить код».')
            return
        text = f'БУМАЖНЫЙ ПРОПУСК\n\nСотрудник: {name}\nТабельный номер: {employee_code}\nКод: {code}\n'
        try:
            Path(path).write_text(text, encoding='utf-8')
        except OSError as error:
            messagebox.showerror('Не удалось сохранить', f'{error}\n\nКод пропуска: {code}')
            return
        messagebox.showinfo('Пропуск создан', f'Файл сохранён:\n{path}\n\nОткройте его и распечатайте.')

    def selected(self):
        selection = self.people.selection()
        if not selection:
            messagebox.showinfo('Выбор', 'Сначала выберите сотрудника в таблице')
            return None
        return selection[0]

    def rotate_pass_code(self):
        person_id = self.selected()
        if not person_id:
            return
        name, employee_code, mode = self.people.item(person_id, 'values')
        if mode != 'Только код':
            messagebox.showerror('Нельзя перевыпустить', 'У выбранного сотрудника пропуск по лицу')
            return
        if not messagebox.askyesno('Перевыпуск кода', 'Старый код сразу перестанет работать. Продолжить?'):
            return

        def done(result):
            self.save_paper_slip(name, employee_code, result['paper_code'])
        self.run(lambda: self.request('POST', '/api/people/' + person_id + '/paper-code'), done)

    def rotate_qr(self):
        person_id = self.selected()
        if not person_id:
            return
        name, employee_code, mode = self.people.item(person_id, 'values')
        if mode != 'По QR':
            messagebox.showerror('Нельзя перевыпустить', 'У выбранного сотрудника пропуск не по QR')
            return
        if not messagebox.askyesno('Перевыпуск QR', 'После отправки новый QR старый перестанет работать. Продолжить?'):
            return

        def done(_result):
            messagebox.showinfo('QR-пропуск', f'Новый QR сотрудника {name} отправлен в Telegram.')
        self.run(lambda: self.request('POST', '/api/people/' + person_id + '/qr'), done)

    def delete(self):
        person_id = self.selected()
        if person_id and messagebox.askyesno('Удаление', 'Удалить сотрудника и отозвать его пропуск?'):
            self.run(lambda: self.request('DELETE', '/api/people/' + person_id), lambda _: self.refresh())

    def rotate_key(self):
        if not messagebox.askyesno('Новый ключ', 'Старый ключ начальства сразу перестанет работать. Продолжить?'):
            return
        path = filedialog.asksaveasfilename(initialdir=str(config.ROOT), initialfile='supervisor_key.txt',
                                            defaultextension='.txt',
                                            filetypes=[('Текстовый файл', '*.txt')])
        if not path:
            return

        def done(result):
            try:
                Path(path).write_text(result['key'] + '\n', encoding='utf-8')
            except OSError as error:
                messagebox.showerror('Ошибка сохранения ключа', f'{error}\nКлюч: {result["key"]}')
                return
            messagebox.showinfo('Ключ создан', result['message'] + f'\nФайл: {path}')
        self.run(lambda: self.request('POST', '/api/supervisor-key/rotate'), done)

    def refresh(self):
        def display(data):
            for tree in (self.people, self.events):
                for item in tree.get_children():
                    tree.delete(item)
            for person in data[0]:
                mode = {'face': 'По лицу', 'code': 'Только код', 'qr': 'По QR'}.get(
                    person['access_mode'], person['access_mode'])
                self.people.insert('', 'end', iid=person['id'],
                                   values=(person['name'], person.get('employee_code', ''), mode))
            for event in data[1]:
                self.events.insert('', 'end', values=(event['time'], event['name'],
                                   'Разрешён' if event['allowed'] else 'Запрещён', event['reason']))
        self.run(lambda: (self.request('GET', '/api/people'), self.request('GET', '/api/events')), display)


if __name__ == '__main__':
    if not config.ADMIN_KEY:
        raise SystemExit('Заполните ADMIN_KEY в .env')
    Admin().mainloop()
