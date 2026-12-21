import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import Login from './Login';

const mockNavigate = jest.fn();
const mockLogin = jest.fn();
const mockToast = jest.fn();
const mockLocation = { search: '' };
const mockForgot = jest.fn();
const mockDemoPersonas = jest.fn();
const mockLoginDemo = jest.fn();
jest.mock('../lib/api', () => ({ api: {
  forgotPassword: (...args) => mockForgot(...args),
  oauthProviders: async () => ({ providers: [] }),
  demoPersonas: (...args) => mockDemoPersonas(...args),
} }));

jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useLocation: () => mockLocation,
  Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a>,
}));
jest.mock('../store/useSessionStore', () => ({
  useSessionStore: (select) => select({ loginWithPassword: mockLogin, loginDemo: mockLoginDemo, lang: 'ru' }),
}));
jest.mock('../store/useUiStore', () => ({ useUiStore: (select) => select({ showToast: mockToast }) }));
jest.mock('../components/shell/Brand', () => ({ Logo: () => <span>erik</span>, LangToggle: () => null }));

beforeEach(() => {
  jest.clearAllMocks();
  mockLocation.search = '';
  mockLogin.mockResolvedValue({ user: {} });
  mockDemoPersonas.mockResolvedValue({ enabled: false, personas: [] });
  mockLoginDemo.mockResolvedValue({ user: { role: 'vol' } });
});

const PERSONAS = [
  { key: 'volunteer', label: 'Волонтёр', labelKz: 'Ерікті', hint: 'Аружан', hintKz: 'Аружан', icon: 'users', to: '/feed' },
  { key: 'admin', label: 'Администратор', labelKz: 'Әкімші', hint: 'Модерация', hintKz: 'Модерация', icon: 'lock', to: '/admin' },
];

test('demo login buttons and credentials are absent when demo mode is off', async () => {
  render(<Login />);
  await waitFor(() => expect(mockDemoPersonas).toHaveBeenCalled());
  for (const name of [/Волонтёр/, /Координатор/, /НКО/, /Администратор/]) {
    expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
  }
  expect(screen.queryByText(/admin123/)).not.toBeInTheDocument();
});

test('demo mode shows persona buttons that sign in without a password', async () => {
  mockDemoPersonas.mockResolvedValue({ enabled: true, personas: PERSONAS });
  render(<Login />);
  fireEvent.click(await screen.findByRole('button', { name: /Волонтёр/ }));
  await waitFor(() => expect(mockLoginDemo).toHaveBeenCalledWith('volunteer'));
  expect(mockNavigate).toHaveBeenCalledWith('/feed');
  const admin = screen.getByRole('button', { name: /Администратор/ });
  await waitFor(() => expect(admin).not.toBeDisabled());
  fireEvent.click(admin);
  await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/admin'));
  expect(screen.queryByText(/admin123/)).not.toBeInTheDocument();
});

test('invalid credentials do not claim the backend is offline', async () => {
  mockLogin.mockRejectedValueOnce({ status: 401 });
  render(<Login />);
  fireEvent.change(screen.getByPlaceholderText('you@example.kz'), { target: { value: 'absent@example.kz' } });
  fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'password1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Войти', exact: true }));
  await waitFor(() => expect(mockToast).toHaveBeenCalledWith(expect.stringContaining('Неверный email')));
});

test('disabled email does not claim a reset email was sent', async () => {
  mockForgot.mockRejectedValueOnce({ status: 503, data: { error: 'Отправка писем не настроена' } });
  render(<Login />);
  fireEvent.change(screen.getByPlaceholderText('you@example.kz'), { target: { value: 'person@example.kz' } });
  fireEvent.click(screen.getByRole('button', { name: 'Забыли пароль?' }));
  await waitFor(() => expect(mockToast).toHaveBeenCalledWith('Отправка писем не настроена'));
});

test.each([
  ['/g/PARK18', '/g/PARK18'],
  ['https://outside.example', '/feed'],
])('login returnTo %s honors only an invitation path', async (returnTo, destination) => {
  mockLocation.search = `?returnTo=${encodeURIComponent(returnTo)}`;
  render(<Login />);
  expect(screen.getByRole('link', { name: 'Создать' })).toHaveAttribute('href', destination === '/feed' ? '/register' : '/register?returnTo=%2Fg%2FPARK18');
  fireEvent.change(screen.getByPlaceholderText('you@example.kz'), { target: { value: 'ivan@example.kz' } });
  fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'password1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Войти', exact: true }));
  await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith(destination));
  expect(mockLogin).toHaveBeenCalledWith({ identifier: 'ivan@example.kz', password: 'password1' });
});

test.each(['', '?returnTo=%2Fg%2FPARK18'])('administrator enters the admin workspace immediately (%s)', async (search) => {
  mockLocation.search = search;
  mockLogin.mockResolvedValue({ user: { user_type: 'admin', role: 'vol' } });
  render(<Login />);
  fireEvent.change(screen.getByPlaceholderText('you@example.kz'), { target: { value: 'admin@example.kz' } });
  fireEvent.change(screen.getByPlaceholderText('••••••••'), { target: { value: 'password1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Войти', exact: true }));
  await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/admin'));
  expect(mockNavigate).not.toHaveBeenCalledWith('/feed');
});
